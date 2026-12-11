"""What the Convert OME-TIFF form holds, as one typed object.

The form was a set of boxes the page read back by asking each one, and set from a dozen places (a suggestion read off the
file, a queued job being shown, a mirror flip). The values are fields here, held as typed (strings for the boxes, as
``datasets.ome_import.ome_import_compute.RawFields`` reads them); the controls are specs (``datasets.ome_import.controls``)
on one binder. The two folders are kept equal to the page's ``widgets.path_field.PathField``s, which own what a path says
about itself.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class OmeImportState:
    """The Convert OME-TIFF form and what the page knows of the run."""

    source: str = ""
    destination: str = ""
    rows: str = "1"
    cols: str = "1"
    origin: str = "A01"
    direction: str = "row"
    #: Snake (alternate lines run backwards) rather than raster.
    snake: bool = True
    fovs: str = ""
    stride: str = ""
    #: What the page does with a Z stack: ``"kept"`` or ``"max_projection"``; read only while ``z_offered`` is set.
    z_import: str = "kept"
    #: Whether the *Z stacks* row is offered: only for a file whose deepest position holds more than one plane.
    z_offered: bool = False
    #: "Keep every nth Z-plane" as typed; blank keeps every plane. Read only while ``z_offered`` is set.
    z_stride: str = ""
    frame_order: str = "single"
    workers: str = ""
    #: Which way the stage's axes run against the plate (``stage_layout.mirrored``): the person's answer.
    flip_x: bool = False
    flip_y: bool = False
    #: Whether the *Frame order* row is offered: only for a single packed image, whose frames it orders.
    frame_order_offered: bool = False
    #: A path the person clicked is what will be used, so the grid boxes would accept input and discard it.
    path_clicked: bool = False
    running: bool = False
    #: The destination of the last successful conversion, which *Open dataset in Analyze* opens.
    dest_root: str = ""
