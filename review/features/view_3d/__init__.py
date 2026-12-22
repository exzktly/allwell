"""The 3-D view: a window that turns one field's stack and its cells in three dimensions (tracker row R18, option E).

A removable feature with no rail entry: other pages reach it only through its ``view_3d.open`` service and build their entry
control only when that service exists. vispy and PyOpenGL are imported in one module, ``canvas_view``, and only after the graphics
check (``_gl_probe``, a separate process) has passed. ARCHITECTURE.md's *3-D view* section has the whole design.
"""
