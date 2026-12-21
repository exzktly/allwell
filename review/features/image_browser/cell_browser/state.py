"""Cell Browser feature-local state (Qt-free dataclass)."""

from __future__ import annotations

from typing import Any
from dataclasses import dataclass, field

from review.features.image_browser.cell_browser.collect import (
    CellDescriptor,
    Criterion,
    SortKey,
)

#: Cells loaded per "page" before the user must click "Load next N".
DEFAULT_PAGE_SIZE = 50
#: Per-cell thumbnail edge (px) in the grid (a Centre plane tile, and a side view's XY crop).
THUMB_PX = 110
#: Hard ceiling on cells materialised at once (memory guard).
MAX_TOTAL = 5000


@dataclass
class CellBrowserState:
    """Live state for the Cell Browser tab.

    ``criteria`` / ``timepoints`` / ``fovs`` define the filter; ``sort_keys``
    defines the gallery order; ``cells`` is the last collected result;
    ``loaded`` tracks how many of them have thumbnails so "Load next N" knows
    where to resume.
    """

    criteria: list[Criterion] = field(default_factory=list)
    timepoints: list[float] = field(default_factory=list)   # empty = all
    fovs: list[str] = field(default_factory=list)           # empty = all
    sort_keys: list[SortKey] = field(default_factory=list)  # empty = natural order
    channels_on: list[str] = field(default_factory=list)    # channel tokens shown
    show_boundaries: bool = True
    use_tophat: bool = False   # False = raw image, True = corrected (top-hat)
    # Caption each crop with the active channel's smFISH spot count (N9). The
    # count is read into CellDescriptor.spot_count at collect time.
    label_spot_count: bool = False
    #: How many cells matched before the ``MAX_TOTAL`` cap — what the count label
    #: names as the total, so a capped gallery does not read as the whole match.
    n_matched: int = 0
    # Source cells from the active scatter gate(s) instead of the criteria (N1).
    # When True, collect_cells uses the scatter gate inclusion mask and the
    # criteria editor is disabled (the gate is the numeric filter).
    scatter_gate_mode: bool = False
    #: The saved-cell set the gallery shows instead (``core/cell_sets``), or None.
    saved_cells: str | None = None
    page_size: int = DEFAULT_PAGE_SIZE
    # What the display controls hold now — staged: none of it reaches the gallery until Generate copies it to the
    # settings above (``controller.apply_filters``), so a page loaded by "Load next" is drawn as the gallery was.
    want_boundaries: bool = True
    want_tophat: bool = False
    want_spot_counts: bool = False
    want_page_size: int = DEFAULT_PAGE_SIZE
    #: What each tile shows (``tiles_compute.TILE_MODES``): the staged choice, and the one the gallery was drawn with.
    want_tile_mode: str = "centre"
    tile_mode: str = "centre"
    #: A page is being composed by the worker; "Load next" is greyed meanwhile.
    loading_page: bool = False
    #: A status note (a removed row) to say after the count once the drawing page finishes (``controller.say_note``).
    pending_note: str = ""
    cells: list[CellDescriptor] = field(default_factory=list)
    #: Generate has run, so an empty ``cells`` is a result (an edit may bring a cell back), not a gallery never made.
    generated: bool = False
    #: The wells the generated cells came from, so a gallery an erase emptied still names the edit that emptied it.
    generated_wells: set[str] = field(default_factory=set)
    loaded: int = 0
    #: Tiles that could not be drawn for a reason the loader named (``frame_notes``): sentence -> how many.
    unshown: dict[str, int] = field(default_factory=dict)
    #: The Z stretch lines of each side-view tile that has landed, by gallery index: the count line prints them when every tile
    #: shares one (``tiles_compute.shared_stretch``).
    side_lines: dict[int, tuple[str, ...]] = field(default_factory=dict)
    gaps: dict[str, set] = field(default_factory=dict)   # channel -> plane numbers its member does not hold, over the tiles drawn
    flat_failed: bool = False       # the flat-field the tiles should divide out could not be built: they show the raw planes
    flat_applied: bool = False      # some page of strips or side views was divided by the flat field (said after the count)
    #: The Segmentation page's Stage was Flat-field when Generate was pressed: strips and side views divide the flat field out.
    divide_flat: bool = False
    #: A page held until the flat-field it divides out has been built: ``(dataset generation, {kind: resume})``
    #: (``controller.flat_plans``), ``None`` when nothing is held.
    flat_waiting: Any = None
    #: The page loading now estimates each field's flat field from the mean of its planes (``gaussian``, Q209), which the count line says with its cost.
    flat_estimating: bool = False

    @property
    def remaining(self) -> int:
        return max(0, len(self.cells) - self.loaded)
