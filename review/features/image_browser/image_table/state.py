"""Image Table tab — typed feature-local state.

Per ARCHITECTURE.md §5.9 the Image Table's runtime *data* (selections, axis
choices, display options, export settings, and the per-generate caches) lives
here as a typed dataclass aggregated on ``AppState`` (``ctx.state.image_table``),
rather than as loose ``ctx._image_table_*`` attributes. Qt widget handles (the
selector-cell combos, LUT QLineEdit pairs, dropdowns, menu actions, the
``CropTool`` helper, the sidebar plate) deliberately stay on ``ctx`` as
residual coupling — only plain data moves here.

Qt-free: imports only stdlib, so controllers can import it with no cycle (the
``tests/test_guardrails.py`` import contract enforces that boundary).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from review.domain.z_view import ZView

#: The channel token of a cell that blends every selected channel (the shelf's Overlay switch): never a real
#: channel. ``image_compose`` re-exports it, where the renderers that detect it import it from.
OVERLAY_CHAN = "⊕ OVERLAY"


@dataclass
class ImageTableState:
    """Image Table data + options + per-generate caches.

    ``rows`` / ``cols`` mirror the grid spinners; ``row_axis`` / ``col_axis``
    are the layout-builder axis keys ("channel"/"well"/"timepoint"/"fov").
    ``active_wells`` / ``active_channels`` are the sidebar / dropdown
    multi-selections. ``zoom`` is the only global display option; top-hat /
    boundaries / binary are per-row (on the LUT/Display boxes). ``last_render``
    / ``image_cache`` are the hot-path bookkeeping rebuilt by
    ``image_table_generate`` (not persisted); neither holds decoded pixels —
    those live only in the bounded cache in ``data/image_discovery``.
    """

    # selections
    active_wells: set = field(default_factory=set)
    active_channels: set = field(default_factory=set)

    # grid + layout axes
    rows: int = 2
    cols: int = 3
    row_axis: str = "channel"
    col_axis: str = "timepoint"

    # Nested / compound axes: each of rows and columns can be an ORDERED list of
    # dims (outer→inner), e.g. row_dims=["well", "channel"]. row_vals / col_vals
    # then become the mixed-radix Cartesian product of the chosen dims, so >2
    # dimensions can vary at once (e.g. wells × channels on rows, timepoints
    # across columns). Empty list = fall back to the single row_axis / col_axis
    # (today's flat behaviour), so saved view-state round-trips unchanged.
    row_dims: list = field(default_factory=list)
    col_dims: list = field(default_factory=list)
    # Per-dimension selection filters for the product (mirror active_wells /
    # active_channels for the other two dims) so a nested product doesn't explode.
    active_timepoints: set = field(default_factory=set)
    active_fovs: set = field(default_factory=set)

    # grouped / tiled layout. ``group_size`` wraps the COLUMNS axis into
    # vertically-stacked bands of this many columns; the ROWS axis repeats per
    # band. 0 = off (one band → today's flat layout). ``group_row_span`` records
    # how many row-axis values (e.g. channels) each band spans, so the LUT
    # row→group mapping (shared-per-channel LUT across bands) can be rebuilt and
    # survives view-state restore. Set by image_table_build_layout; 0 when not
    # grouped.
    group_size: int = 0
    group_row_span: int = 0

    # display options. Top-hat / boundaries / binary are now per ROW (stored on
    # the per-row LUT/Display boxes — see grid_view.build_lut_row), not global.
    zoom: float = 1.0

    # Rendered-grid spacing (px), independently user-tunable (Spacing ▾ in the
    # action strip). ``cell_gap`` is the gap between adjacent cells within a
    # group; ``row_group_gap`` / ``col_group_gap`` are the extra gaps inserted
    # between facet groups down the rows / across the columns (the non-uniform
    # spacing of the grouped view — different axes can differ).
    cell_gap: int = 2
    row_group_gap: int = 18
    col_group_gap: int = 18

    # Rendered-table label font sizes (px). ``label_font_pt`` sizes the per-value
    # axis labels (and the corner); ``group_font_pt`` sizes the facet-group band
    # strips. Tunable from the Properties sidebar.
    label_font_pt: int = 11
    group_font_pt: int = 11

    # Scale bar (burned into the rendered pixels so live grid == export). The bar is
    # ``round(scale_bar_um / pixel_size_um)`` px long, drawn in ``scale_bar_img_corner``
    # of the image, on the cell(s) selected by ``scale_bar_cells`` ("all", or a grid
    # corner "tl"/"tr"/"bl"/"br"). ``scale_bar_show`` is the master on/off switch and
    # defaults ON, so simply entering a pixel size (the one value the pipeline can't
    # supply — bar length defaults to 50 µm) draws the bar; the toggle then hides it
    # without clearing the values. ``pixel_size_um`` defaults to 0 (= no bar) so a
    # fresh table never shows a wrong-scale bar before it's calibrated.
    scale_bar_show: bool = True
    pixel_size_um: float = 0.0
    scale_bar_um: float = 50.0
    scale_bar_cells: str = "br"
    scale_bar_img_corner: str = "br"
    scale_bar_color: str = "auto"   # "auto" = black/white per local contrast
    # Bar thickness in px-at-a-nominal-240 px cell (scaled to each image like the
    # label font). User-tunable because a too-thin bar can disappear on downscale.
    scale_bar_thickness_px: int = 4
    # Write the bar's length ("50 µm") beside it. On by default: a bar with no
    # length on it says nothing a reader can use without the figure legend.
    scale_bar_label: bool = True

    # Burned-in cell labels (identity text drawn into the pixels). ``label_mode``
    # "none"/"identity"; ``label_cells`` picks which cell(s) ("all" or a grid corner);
    # ``label_img_corner`` is the in-image position; the rest are type styling.
    label_mode: str = "none"
    label_cells: str = "all"
    label_img_corner: str = "tl"
    label_font_px: int = 12
    label_color: str = "white"
    label_bg: bool = True

    # What Generate makes of the layout the shelf describes: "table" draws it as
    # the grid below, "movie" plays it over the timepoints and writes a file
    # (``_movie``). The movie_* fields are the movie's settings, edited on the
    # Output row above the action strip (``_output_controls``) and saved with
    # the view state like the display options above.
    output: str = "table"
    movie_fps: int = 4
    movie_fmt: str = "mp4"
    movie_cell_size: str = "standard"
    movie_show_time: bool = True

    # composite: the shelf's per-root Separate↔Overlay switch. When True the
    # channel axis collapses to a single entry (the OVERLAY_CHAN sentinel value)
    # and each cell additively blends (LUT-colored RGB summed, clipped to white)
    # every selected channel into one image — "blend this root's channels into one
    # cell". The layout emits the sentinel (grid_layout._axis_dim_values) and the
    # renderers (controller.image_table_generate + export) blend it via
    # image_compose.overlay_cell_rgb.
    composite: bool = False

    # export-dialog settings (pad/cell-gap/titles/dpi/transparent-bg)
    export_opts: dict = field(default_factory=dict)

    # Builder (root + nested-channels tree) authoring state.
    # ``channel_opts`` maps a channel token as it appears on an axis (e.g.
    # "GFP" or "GFP (binary)") -> a ChannelSpec-as-dict (render/boundary/
    # colormap/lut/log). The render seam (image_compose._row_* helpers) reads
    # this by the cell's channel, so per-channel display travels with the
    # channel regardless of which axis it sits on. ``fixed_vals`` remembers the
    # single value each off-axis root dimension is pinned to (the Fixed panel);
    # it mirrors the global_*_cb widgets that ``_fixed_off_axis`` reads, so the
    # Qt-free spec round-trip and persistence don't need the widgets.
    channel_opts: dict = field(default_factory=dict)
    fixed_vals: dict = field(default_factory=dict)

    # per-generate caches (rebuilt each render; never persisted)
    # {(row, col): None} — which cells the last Generate drew, NOT their pixels.
    # Holding each cell's frame here pinned the whole grid's pixels for as long as
    # the table was on screen, outside any cache budget; the consumers that read
    # it (export, the composite column) lazy-load a missing array instead, which
    # is a decode-cache hit.
    last_render: dict = field(default_factory=dict)
    image_cache: dict = field(default_factory=dict)
    #: The grid on screen was drawn before a saved mask edit of one of its wells (``_outlines.image_table_refresh_outlines``
    #: while the page was not showing); activating the page draws it again. Not persisted.
    outlines_stale: bool = False
    # Pooled Auto-LUT window per base channel, {chan_lower: (lo, hi)}, computed each
    # Generate so a channel left on Auto uses ONE brightness window across every cell
    # (comparable) instead of each cell auto-fitting independently. Not persisted.
    auto_lut_by_channel: dict = field(default_factory=dict)
    # The data's (min, max) per base channel over every LUT-bearing cell of the last
    # Generate, Auto or not: what a LUT row's range slider spans. Not persisted.
    data_range_by_channel: dict = field(default_factory=dict)
    # Set of (well, chan_lower, variant, tp, fov) tuples the parallel prefetch
    # (_prefetch._prefetch_cell_arrays) has already warmed, across Generates —
    # separate from image_cache (which holds ref-dicts, not a per-image marker)
    # so a second Generate on an unchanged grid skips re-submitting work to the
    # thread pool instead of just cheaply re-hitting _load_array's own caches.
    prefetched_cells: set = field(default_factory=set)
    # (well, chan_lower, variant) scans that came up empty during the CURRENT
    # render pass, cleared at the top of each Generate / export run. It stops one
    # pass from re-scanning the same missing well/channel once per cell without
    # writing the miss into ``image_cache``, which outlives the pass — an empty
    # scan there would pin "no images here" for the session, so a drive that
    # stalled for a moment would leave a permanently half-empty grid.
    scan_misses: set = field(default_factory=set)
    # (well, chan_lower, tp, fov) cells that asked for the corrected (top-hat)
    # image during the CURRENT render pass and were served the raw frame because
    # the corrected set does not cover them. Same per-pass lifetime as
    # ``scan_misses``; the Generate status line reports its size so a grid that
    # mixes corrected and raw frames says so instead of reading as uniform.
    raw_fallbacks: set = field(default_factory=set)
    # ``((well, chan_lower, variant), reason)`` pairs whose image inventory was
    # TRUNCATED — the walk over the archive or folder raised part way and
    # returned what it had. Distinct from ``scan_misses``, which records a scan
    # that legitimately found nothing: a truncated inventory holds real images,
    # so the grid draws and looks finished while frames the dataset holds are
    # simply absent from it. Same per-pass lifetime as the other two, and the
    # Generate status line reports it for the same reason.
    partial_scans: set = field(default_factory=set)
    # ``(well, chan_lower, tp, fov)`` cells whose scale bar was REFUSED during
    # the CURRENT render pass because the bar is longer than the cell can hold.
    # The bar's length is what states the physical scale, so it is never drawn
    # short; a refused cell simply carries no bar, and this is what lets the
    # status line say which cells lost one. Without it a narrow crop looks like
    # a cell the user never asked a bar for. Same per-pass lifetime as the three
    # records above.
    scale_bar_refusals: set = field(default_factory=set)
    # ``((well, tp, token_lower), note)`` for each nanowell frame
    # (``review/data/nanowell_images``) the CURRENT pass drew short or could not
    # draw — tiles with no image, nanowells with no value of the metric or no
    # position, a scale bar it cannot carry because its scale is unknown — so
    # the status line and the saved figure's line say what the frame leaves out.
    # Same per-pass lifetime as the records above.
    nanowell_frame_notes: set = field(default_factory=set)
    # ``(well, token_lower, tp) -> k``: how many times finer than its frame a
    # cropped metric map was last drawn (``image_compose._finer_metric_map``),
    # so its scale bar is measured on the pixels actually drawn.
    nanowell_display_scale: dict = field(default_factory=dict)

    #: Why this pass planned **no bar at all**, or ``""`` when it planned one.
    #:
    #: The set above records a bar that was computed per cell and would not fit.
    #: It cannot record the other half — a bar that was never computed, because
    #: the pixel size is unset, the length is zero, or "Show on" names no cell —
    #: since the code that records it is guarded on a bar length above zero. So
    #: those cases drew nothing, said nothing, and left **Show scale bar** ticked
    #: above a grid with no bar and no explanation anywhere. Same per-pass
    #: lifetime as the records above.
    scale_bar_plan_note: str = ""

    #: ``{(well, base_chan): {(fov, tp): {nid: MFI}}}`` behind the hover
    #: readout's MFI suffix, built once per well and channel on first hover
    #: (``_hover_mfi.mfi_frame``) so moving across cells never re-reads a well's
    #: rows on the UI thread. Session lifetime, replaced on every dataset load.
    mfi_index: dict = field(default_factory=dict)

    #: Which dataset load the caches above describe. ``clear_caches`` bumps it,
    #: and the hover readout stamps every background lookup and its one held
    #: frame with it, so a lookup queued before a swap cannot be served (or
    #: written) after it, and a cell drawn for the previous dataset quotes no MFI.
    generation: int = 0

    #: The ``fixed_vals["plane"]`` token the grid on screen was drawn at, taken when Generate starts (``None`` before any
    #: Generate of this dataset). The Plane chip writes ``fixed_vals`` a moment after it is moved, long before Generate, so
    #: everything that describes or re-reads the drawn cells (the hover, the labels, the exports) reads this, never the chip.
    drawn_plane: str | None = None
    #: ``(token it was clamped to, sentence)`` when a restore pinned a saved plane deeper than this dataset to its last
    #: plane. The status line a restore sets is replaced by the load's own "Loaded n wells", so Generate says it again
    #: (``plane_clamp_clause``) for as long as the grid is drawn at that plane.
    plane_clamp: tuple[str, str] | None = None

    def clear_caches(self) -> None:
        """Drop every per-dataset render / image / hover cache (the load calls this).

        Replaces each container rather than emptying it: a background job that
        captured the old one (the prefetch, a hover MFI lookup) then writes into
        an orphan instead of into the new dataset's cache.
        """
        self.generation += 1
        self.drawn_plane = None
        self.plane_clamp = None
        self.last_render = {}
        self.outlines_stale = False
        self.image_cache = {}
        self.mfi_index = {}
        self.auto_lut_by_channel = {}
        self.data_range_by_channel = {}
        self.prefetched_cells = set()
        self.scan_misses = set()
        self.raw_fallbacks = set()
        self.partial_scans = set()
        self.scale_bar_refusals = set()
        self.nanowell_frame_notes = set()
        self.nanowell_display_scale = {}
        self.scale_bar_plan_note = ""

    def effective_row_dims(self) -> list:
        """Ordered row dimensions — ``row_dims`` if set, else ``[row_axis]``.

        Lets the layout code treat the flat (single-axis) and nested (multi-dim)
        cases uniformly, and keeps saved states that only have ``row_axis`` working
        with no migration."""
        return list(self.row_dims) if self.row_dims else [self.row_axis]

    def effective_col_dims(self) -> list:
        """Ordered column dimensions — ``col_dims`` if set, else ``[col_axis]``."""
        return list(self.col_dims) if self.col_dims else [self.col_axis]


# ── Builder value model (root + nested-channels tree) ───────────────────────
# The drag-and-drop shelf edits a ``TableSpec`` and flattens it onto the fields
# above via ``spec_to_state_fields`` (and restores via ``spec_from_state``). Pure
# data, so the mapping is unit-testable with no Qt.

_ROOT_DIMS = ("well", "timepoint", "fov")
#: Dimensions that can be pinned under *Fixed* and never put on an axis: a plane of a Z-stack. Rows, columns and a movie
#: through Z are later work, so ``plane`` is deliberately not in :data:`_ROOT_DIMS` (which is what a chip may be dragged
#: as). It is named ``Plane`` everywhere the application says it.
FIXED_ONLY_DIMS = ("plane",)
#: The word each pinnable dimension goes by on a chip and in the shelf's summary line.
ROOT_LABEL = {"well": "Well", "timepoint": "Timepoint", "fov": "FOV", "plane": "Plane"}
#: The values of ``fixed_vals["plane"]``: the stored token is never the label (a plane *number* on screen, an *index* in
#: the saved layout), so a restore cannot mis-pin when the labels shift.
PLANE_MEASURED = "measured"
_PLANE_PREFIX = "plane:"
# Mirror of ``data/frame_load.py``'s variant suffixes, which are the source of
# truth. Duplicated rather than imported so this module stays stdlib-only: the
# loader reaches numpy transitively, and the shelf's spec mapping must stay
# importable without it. ``test_image_table_state_suffixes_match_frame_load``
# fails if the two ever drift.
# ``corrected`` deliberately has no suffix: it is the default render, so leaving
# its token bare keeps every previously saved view's ``channel_opts`` keys valid.
_BINARY_SUFFIX = " (binary)"
_MASK_SUFFIX = " (mask)"
_RAW_SUFFIX = " (raw)"
_RENDER_SUFFIXES = {
    "threshold": _BINARY_SUFFIX,
    "mask": _MASK_SUFFIX,
    "raw": _RAW_SUFFIX,
}


@dataclass
class ChannelSpec:
    """A nested channel + the render options applied on top of its base image.

    ``render`` ∈ {raw, corrected, mask, threshold}; ``boundary`` overlays cell
    outlines; ``colormap``/``lut_min``/``lut_max``/``log`` are the LUT. These map
    onto the per-row Source / Boundaries / Binary / colormap the renderer reads,
    but keyed by the channel so display travels with the channel on either axis.
    """

    channel: str
    render: str = "corrected"
    boundary: bool = False
    colormap: str = "Greys"
    lut_min: float | None = None
    lut_max: float | None = None
    log: bool = False
    # Binary renders only: give every label id its own colour instead of painting
    # them all white, so two nuclei that touch are not one shape.
    label_colors: bool = False
    # Auto window per cell instead of one window pooled across the grid. Pooling
    # is what makes brightness comparable from well to well, and it can leave a
    # dim well near-black; this trades the comparison for visibility, and the
    # colour key under the grid says which one is in force.
    auto_per_cell: bool = False
    # Nanowell fold changes only: centre the Auto window on "no change" — (1/k, k)
    # for a ratio, (-m, m) for a fold change already on a log scale — so a
    # diverging colormap's midpoint means unchanged. Off, Auto is the data's own
    # min and max, as on every other row.
    centre_on_change: bool = False

    def axis_token(self) -> str:
        """Token this channel contributes to an axis / ``active_channels``.

        The render mode is part of the token, because the token is the identity
        the whole grid is built on: ``spec_to_state_fields`` keys ``channel_opts``
        by it and ``grid_layout._axis_dim_values`` derives the channel axis from
        those keys. A token that ignored the render would give the same channel
        shown two ways — its image and its cell mask — one key and therefore one
        row, and the second chip would vanish silently.

        ``corrected`` keeps the bare token so previously saved views still
        resolve; the other three ride ``"<CHAN> (raw|mask|binary)"``.
        """
        from review.data.nanowell_images import is_nanowell_frame

        if is_nanowell_frame(self.channel):
            # A nanowell frame has no render variants, and a metric's label is
            # prose (``log₂``, ``n₀``) that upper-casing would break.
            return str(self.channel or "").strip()
        base = str(self.channel or "").strip().upper()
        return f"{base}{_RENDER_SUFFIXES.get(self.render, '')}"

    def to_dict(self) -> dict:
        return {
            "channel": self.channel, "render": self.render,
            "boundary": bool(self.boundary), "colormap": self.colormap,
            "lut_min": self.lut_min, "lut_max": self.lut_max, "log": bool(self.log),
            "label_colors": bool(self.label_colors),
            "auto_per_cell": bool(self.auto_per_cell),
            "centre_on_change": bool(self.centre_on_change),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> ChannelSpec:
        d = d or {}
        return cls(
            channel=d.get("channel", ""), render=d.get("render", "corrected"),
            boundary=bool(d.get("boundary", False)), colormap=d.get("colormap", "Greys"),
            lut_min=d.get("lut_min"), lut_max=d.get("lut_max"), log=bool(d.get("log", False)),
            label_colors=bool(d.get("label_colors", False)),
            auto_per_cell=bool(d.get("auto_per_cell", False)),
            centre_on_change=bool(d.get("centre_on_change", False)),
        )


@dataclass
class Axis:
    """One shelf axis: a root facet dim (or None) with channels nested under it."""

    root: str | None = None
    channels: list[ChannelSpec] = field(default_factory=list)
    overlay: bool = False

    def dims(self) -> list[str]:
        """Ordered dims this axis contributes: root (outer) then 'channel' (inner)."""
        out: list[str] = []
        if self.root:
            out.append(self.root)
        if self.channels:
            out.append("channel")
        return out


@dataclass
class TableSpec:
    """The whole builder tree. ``fixed`` = the pinned value of each root dim not on
    an axis (the derived Fixed panel); ``filters`` = per-root value filters."""

    rows: Axis = field(default_factory=Axis)
    cols: Axis = field(default_factory=Axis)
    fixed: dict[str, str] = field(default_factory=dict)
    wrap: int = 0
    # Plate (96-well) mode: lay each well's image out in true plate positions —
    # rows = plate row (A–H), cols = plate column (1–12) — using the builder's first
    # channel as the (fixed) image. Mutually exclusive with wrap. When set,
    # ``spec_to_state_fields`` overrides the axes with the virtual well_row/well_col
    # dims regardless of what roots/channels sit in the zones.
    plate: bool = False
    # Plate mode turned on its side (Layout ▾ → Transpose): plate columns (1–12) down
    # the rows and plate rows (A–H) across. Only read in Plate mode.
    plate_transposed: bool = False
    filters: dict[str, set] = field(default_factory=dict)

    def channel_axis(self) -> str | None:
        if self.rows.channels:
            return "rows"
        if self.cols.channels:
            return "cols"
        return None


def plate_overlays(spec: TableSpec) -> bool:
    """Whether a Plate-mode table blends its channels: the axis carrying them has Overlay on, and there is more
    than one to blend. Outside Plate mode the same switch reaches ``composite`` directly."""
    ax = spec.channel_axis()
    if ax is None:
        return False
    axis = spec.rows if ax == "rows" else spec.cols
    return bool(axis.overlay) and len(axis.channels) > 1


def transpose_spec(spec: TableSpec) -> bool:
    """Swap the table's rows and columns in place: whatever ran down the rows runs across, and the reverse.

    Each axis moves whole — its root, the channels nested under it and its Overlay switch — so a transposed table
    shows the same images, each in the cell its row and column now name. The Fixed values and filters belong to
    neither axis and stay. Wrap stays as set: it bands whichever axis is now the columns.

    In Plate mode the rows and columns are the plate's own whatever the shelf's axes hold, so it is the plate that
    turns: plate columns (1–12) run down the rows and plate rows (A–H) across, and back again on a second transpose
    (``plate_transposed``). The shelf's axes are left as they are. Always returns ``True``.
    """
    if getattr(spec, "plate", False):
        spec.plate_transposed = not getattr(spec, "plate_transposed", False)
        return True
    spec.rows, spec.cols = spec.cols, spec.rows
    return True


def plane_token(kind: str, plane_index: int | None = None) -> str:
    """The ``fixed_vals["plane"]`` token for a Show choice: ``"measured"``, ``"max"``, ``"mean"`` or ``"plane:<index>"``
    (0-based, as every JSON record in this application stores a plane)."""
    return f"{_PLANE_PREFIX}{int(plane_index)}" if kind == "plane" else str(kind)


def plane_view(token) -> ZView:
    """The :class:`~review.domain.z_view.ZView` a ``fixed_vals["plane"]`` token means. A token that names nothing known
    (an older layout, a hand-edited file) is the measured image, which is what the table showed before it had one."""
    from review.domain.z_view import ZView

    text = str(token or "").strip()
    if text in ("max", "mean"):
        return ZView(text)
    if text.startswith(_PLANE_PREFIX):
        try:
            index = int(text[len(_PLANE_PREFIX):])
        except ValueError:
            return ZView.MEASURED
        return ZView("plane", index) if index >= 0 else ZView.MEASURED
    return ZView.MEASURED


def spec_to_state_fields(spec: TableSpec) -> dict:
    """Flatten a ``TableSpec`` onto the existing ImageTableState fields the layout
    math + render seam consume. Pure — no Qt, no ctx."""
    ax = spec.channel_axis()
    channels = (spec.rows.channels if ax == "rows"
                else spec.cols.channels if ax == "cols" else [])
    tokens: list[str] = []
    channel_opts: dict = {}
    for cs in channels:
        tok = cs.axis_token()
        tokens.append(tok)
        channel_opts[tok] = cs.to_dict()
    filt = spec.filters or {}
    fixed_vals = dict(spec.fixed or {})
    if getattr(spec, "plate", False):
        # Plate mode: force the well_row × well_col axes and hold the channel fixed,
        # so each cell is that well's image at (row, col). With Overlay on and more
        # than one channel, the fixed "channel" is the blend of all of them, as it
        # is on any other layout; otherwise it is the first. Pinning the first
        # regardless used to show GFP alone on a GFP + NIR overlay, with the
        # Overlay switch on and the LUT panel listing GFP only.
        overlay = plate_overlays(spec)
        if tokens:
            fixed_vals["channel"] = OVERLAY_CHAN if overlay else tokens[0]
        return {
            "row_dims": ["well_col"] if getattr(spec, "plate_transposed", False) else ["well_row"],
            "col_dims": ["well_row"] if getattr(spec, "plate_transposed", False) else ["well_col"],
            "active_channels": set(tokens),
            "active_timepoints": set(filt.get("timepoint", set()) or set()),
            "active_fovs": set(filt.get("fov", set()) or set()),
            "composite": overlay,
            "group_size": 0,
            "channel_opts": channel_opts,
            "fixed_vals": fixed_vals,
        }
    return {
        "row_dims": spec.rows.dims(),
        "col_dims": spec.cols.dims(),
        "active_channels": set(tokens),
        "active_timepoints": set(filt.get("timepoint", set()) or set()),
        "active_fovs": set(filt.get("fov", set()) or set()),
        "composite": bool(spec.rows.overlay or spec.cols.overlay),
        "group_size": int(spec.wrap or 0),
        "channel_opts": channel_opts,
        "fixed_vals": fixed_vals,
    }


def spec_from_state(state: ImageTableState) -> TableSpec:
    """Reconstruct the builder tree from the flattened state — inverse of
    ``spec_to_state_fields``, for restore + round-trip tests. Pure — no Qt."""
    opts = dict(getattr(state, "channel_opts", None) or {})
    overlay = bool(getattr(state, "composite", False))
    row_dims = list(getattr(state, "row_dims", None) or [])
    col_dims = list(getattr(state, "col_dims", None) or [])
    filters = {
        "timepoint": set(getattr(state, "active_timepoints", None) or set()),
        "fov": set(getattr(state, "active_fovs", None) or set()),
    }
    fixed = dict(getattr(state, "fixed_vals", None) or {})

    plate_dims = {(("well_row",), ("well_col",)): False, (("well_col",), ("well_row",)): True}
    if (tuple(row_dims), tuple(col_dims)) in plate_dims:
        # Plate mode — carry the fixed channel back onto the rows axis so the shelf's
        # channel picker (and the next apply) stay consistent.
        channels = [ChannelSpec.from_dict(opts[tok]) for tok in opts]
        return TableSpec(
            rows=Axis(root=None, channels=channels, overlay=overlay),
            cols=Axis(root=None, channels=[], overlay=False),
            fixed=fixed,
            plate=True,
            plate_transposed=plate_dims[(tuple(row_dims), tuple(col_dims))],
            filters=filters,
        )

    def axis_from(dims) -> Axis:
        dims = list(dims or [])
        root = next((d for d in dims if d in _ROOT_DIMS), None)
        channels: list[ChannelSpec] = []
        if "channel" in dims:
            channels = [ChannelSpec.from_dict(opts[tok]) for tok in opts]
        return Axis(root=root, channels=channels, overlay=overlay if channels else False)

    return TableSpec(
        rows=axis_from(row_dims),
        cols=axis_from(col_dims),
        fixed=fixed,
        wrap=int(getattr(state, "group_size", 0) or 0),
        filters=filters,
    )
