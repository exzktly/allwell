"""StarDist's stand-in (``tests/fixtures/stand_in_stardist``), in this process or in the ones a test starts."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

FOLDER = Path(__file__).parent / "fixtures" / "stand_in_stardist"
PACKAGES = ("stardist", "csbdeep", "tensorflow")


def _held() -> list[str]:
    return [name for name in sys.modules if name.split(".")[0] in PACKAGES]


@contextmanager
def importable(monkeypatch, models: Path):
    """The stand-in for this process and its children, its model kept under *models*. Nothing of it is left behind, or a
    later test would take StarDist for installed."""
    from services import frame_preview

    theirs = {name: sys.modules.pop(name) for name in _held()}
    monkeypatch.setattr(frame_preview, "_GUI_STARDIST_MODEL", None)
    monkeypatch.syspath_prepend(str(FOLDER))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(FOLDER), os.environ.get("PYTHONPATH")))))
    monkeypatch.setenv("KERAS_HOME", str(models))
    try:
        yield
    finally:
        for name in _held():
            del sys.modules[name]
        sys.modules.update(theirs)
