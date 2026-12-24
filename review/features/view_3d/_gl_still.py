"""One picture of the 3-D view, drawn in a process of its own (``python _gl_still.py <folder>``, or ``AllWell --run-gl-still
<folder>`` in the frozen app), for an agent's request (``_agent_still``). The window's canvas draws it (``canvas_view.VolumeCanvas``),
which is never shown on a screen.

The folder holds ``field.npz``, the prepared field and how to draw it. The picture is written beside it as ``picture.npy``.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":      # run by path: Python then looks for modules beside this file, and not in the app's root
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

FIELD, PICTURE = "field.npz", "picture.npy"


def draw(folder: Path) -> None:
    from types import SimpleNamespace

    import numpy as np
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from review.core.lazy import lazy

    volume_canvas = lazy("review.features.view_3d.canvas_view", "VolumeCanvas")     # vispy, once there is an application

    with np.load(folder / FIELD) as held:
        f = {name: held[name] for name in held.files}
    meshes = SimpleNamespace(vertices=f["vertices"], faces=f["faces"], face_label=f["face_label"], drawn=()) if "faces" in f else None
    canvas = volume_canvas(None, on_pick=lambda _cell: None, on_frame=lambda _ms: None, cell_colour=str(f["cell_colour"]),
                          focus_colour=str(f["cell_colour"]))
    canvas.set_data(SimpleNamespace(image=f["image"], clim=tuple(f["clim"].tolist()), meshes=meshes, labels=None),
                    tint=tuple(f["tint"].tolist()), scale=tuple(f["scale"].tolist()), focused=None, show=str(f["show"]))
    canvas.turn(*f["angle"].tolist())
    app.processEvents()
    np.save(folder / f"part-{PICTURE}", canvas.render())
    (folder / f"part-{PICTURE}").replace(folder / PICTURE)         # there whole, or not there: a driver may still crash at the exit
    canvas.close()


def main(argv: list[str]) -> int:
    draw(Path(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
