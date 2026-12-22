"""The 3-D view's graphics check, run in a process of its own (``python _gl_probe.py``, or ``AllWell --run-gl-probe`` in the
frozen app) so that a driver that crashes takes only this process down, never All-Well's window
(``probe_compute``'s docstring has the measurements behind that).

In order, stopping at the first failure: make a ``QApplication``; create a ``QOpenGLContext`` and make it current on a
``QOffscreenSurface``; read ``GL_VERSION``, ``GL_RENDERER`` and ``GL_VENDOR`` through Qt (no PyOpenGL yet); **only if that is
desktop OpenGL 2.1 or newer**, import PyOpenGL and read ``GL_MAX_3D_TEXTURE_SIZE``; then import vispy and draw one tiny scene
holding every visual the window uses (a ``Volume``, a ``Mesh`` with a ``ShadingFilter``, a ``Text``), so a frozen build's missing
backend module, shader folder, PyOpenGL table or font library shows up here rather than in the window.

Prints one line, ``ALLWELL_GL_PROBE {json}``, and exits 0 whatever it found; a crash is read from the missing line. Imports
nothing of All-Well's, so it runs by path with no ``sys.path`` set-up.
"""

from __future__ import annotations

import json
import sys

MARK = "ALLWELL_GL_PROBE "
_GL_VENDOR, _GL_RENDERER, _GL_VERSION = 0x1F00, 0x1F01, 0x1F02


def _version_ok(text: str) -> bool:
    import re

    if re.match(r"\s*OpenGL\s+ES\b", text or "", re.IGNORECASE):
        return False
    m = re.match(r"\s*(\d+)\.(\d+)", text or "")
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (2, 1)


def _draw() -> None:
    """One frame of every visual the window uses, on a small canvas."""
    import numpy as np
    import vispy
    from vispy import scene
    from vispy.visuals.filters import ShadingFilter

    vispy.use("pyside6")
    canvas = scene.SceneCanvas(size=(64, 64), show=False, bgcolor="black")
    try:
        view = canvas.central_widget.add_view()
        view.camera = scene.TurntableCamera(fov=0)
        vol = np.zeros((4, 4, 4), np.float32)
        vol[1:3, 1:3, 1:3] = 1.0
        scene.visuals.Volume(vol, parent=view.scene, method="mip", clim=(0.0, 1.0))
        verts = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0], [0, 0, 3]], np.float32)
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]], np.uint32)
        mesh = scene.visuals.Mesh(vertices=verts, faces=faces, color=(1, 1, 1, 1), parent=view.scene)
        mesh.attach(ShadingFilter())
        scene.visuals.Text("3-D", parent=canvas.scene, color="white", pos=(32, 32), font_size=8)
        view.camera.set_range()
        canvas.render()
    finally:
        canvas.close()


def probe() -> dict:
    report: dict = {"created": False, "version": "", "renderer": "", "vendor": "", "max_3d_texture": None,
                    "draw": "not tried", "missing": "", "vispy": "", "PyOpenGL": ""}
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    report["platform"] = app.platformName()
    ctx = QOpenGLContext()
    if not ctx.create():
        return report
    report["created"] = True
    surface = QOffscreenSurface()
    surface.setFormat(ctx.format())
    surface.create()
    if not ctx.makeCurrent(surface):
        report["created"] = False
        report["current"] = False
        return report
    funcs = ctx.functions()
    report["version"] = str(funcs.glGetString(_GL_VERSION) or "")
    report["renderer"] = str(funcs.glGetString(_GL_RENDERER) or "")
    report["vendor"] = str(funcs.glGetString(_GL_VENDOR) or "")
    if not _version_ok(report["version"]):
        ctx.doneCurrent()
        return report
    try:
        import OpenGL
        from OpenGL import GL
    except ImportError as exc:
        report["missing"] = f"PyOpenGL ({exc})"
        ctx.doneCurrent()
        return report
    report["PyOpenGL"] = str(getattr(OpenGL, "__version__", ""))
    try:
        report["max_3d_texture"] = int(GL.glGetIntegerv(GL.GL_MAX_3D_TEXTURE_SIZE))
    except Exception as exc:  # noqa: BLE001 - any failure is the verdict, reported in the line
        report["max_3d_failure"] = f"{type(exc).__name__}: {exc}"
    ctx.doneCurrent()
    try:
        import vispy
    except ImportError as exc:
        report["missing"] = f"vispy ({exc})"
        return report
    report["vispy"] = str(getattr(vispy, "__version__", ""))
    try:
        _draw()
        report["draw"] = "ok"
    except Exception as exc:  # noqa: BLE001 - any failure is the verdict, reported in the line
        report["draw"] = f"{type(exc).__name__}: {exc}"
    return report


def main() -> int:
    report = probe()
    sys.stdout.write(MARK + json.dumps(report) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
