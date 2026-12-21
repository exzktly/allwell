"""The per-cell 3-D inspector: one cell of a whole-volume dataset, its crop cut three ways at true scale, its surface drawn
from its mask, its area on each plane, the numbers the run measured for it and, where tracked, its place on its track.

Reached by service (``cell_inspector.open``, ``cell_inspector.render_saved``) and by no import from another feature, so a
build without this package offers no *Inspect cell* action anywhere (``ARCHITECTURE.md`` §5.3).
"""
