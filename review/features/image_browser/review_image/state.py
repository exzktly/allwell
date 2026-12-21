"""Review-image and preview/montage domain state.

The Review Image tab and the image-preview panel carried the largest cluster of
loose ``self._*`` attributes on ``ReviewApp`` — view transform, drag /
box-select bookkeeping, decoded-frame caches, overlay colours, and the preview
image maps.

Per the teardown plan this phase is deliberately conservative: these are data
containers with only the few genuinely cohesive behaviours (view reset, cache
invalidation). Widget handles and the lazily-built montage arrays stay on the
app as residual coupling.

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ReviewImageState:
    """Review Image tab state: view transform, interaction bookkeeping,
    decoded-frame caches, and overlay colours.

    ``zoom`` / ``pan_x`` / ``pan_y`` are the canvas view transform;
    ``preserve_view_on_refresh`` keeps them across a redraw. The three
    ``*_cache`` fields memoise the hot decode / threshold paths and are dropped
    by :meth:`clear_caches` when the dataset or overrides change.
    """

    # selection / include-edit
    include_edit_mode: bool = False
    crop_edit_mode: bool = False
    box_anchor: tuple[float, float] | None = None
    box_active: bool = False

    # Armed scope for the drag-delete: which wells / FOVs / timepoints the next
    # rubber-band delete applies to, beyond the frame it is drawn on.
    #
    # ``None`` means "whatever the control row is showing" — the displayed well,
    # FOV or timepoint. An *empty set* is a different thing: the user unchecked
    # every entry in that dropdown, which resolves to no targets at all. The two
    # must not collide, which is why this is ``set | None`` rather than the
    # empty-set-means-all convention ``ImageTableState.active_fovs`` uses.
    #
    # Transient by design: never persisted, and cleared on a dataset swap, so an
    # armed plate-wide scope can never come back on the next session or bind to
    # a different plate's wells.
    delete_scope_wells: set[str] | None = None
    delete_scope_fovs: set[str] | None = None
    delete_scope_tps: set[str] | None = None

    # view transform
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    preserve_view_on_refresh: bool = False

    # drag bookkeeping
    dragging: bool = False
    drag_moved: bool = False
    drag_last_xy: tuple[int, int] = (0, 0)

    # decoded frame
    base_pil: object = None
    is_tif: bool = False
    last_fluor_arr: object = None
    # Per-channel display LUT moved to the shared ``AppState.image_view``
    # (core/image_view_state.py) so Review Image and the Image Table share one
    # brightness-per-channel default (S4).

    # caches (hot path)
    frame_cache: dict | None = None
    include_cache: dict = field(default_factory=dict)
    threshold_map_cache: dict = field(default_factory=dict)
    #: ``{(well, fov, tp, override_version, rule key): {nid: size class}}`` (``collect.review_build_size_class_map``).
    size_class_cache: dict = field(default_factory=dict)
    override_version: int = 0
    # {nucleus_id: mean fluorescence intensity} for the currently displayed
    # channel / FOV / timepoint — rebuilt each full refresh so the hover tooltip
    # can report the cell-under-cursor's MFI without re-slicing the CSV per move.
    mfi_by_nid: dict | None = None
    #: Which verdict layers removed each excluded cell, for the hover readout.
    #: Rebuilt by the renderer on every refresh alongside ``mfi_by_nid``, and
    #: only while the "Why removed" overlay is on -- building it reads the
    #: well's rows. ``None`` means the overlay is off, which the readout has to
    #: tell apart from "on, and this cell is included".
    exclusion_reasons_by_nid: dict | None = None

    # render options
    # Which image stage the canvas shows: "corrected" (final = flat-field +
    # background, the saved top-hat image — default), "raw" (unprocessed
    # fluorescence), or "flatfield" (raw with only the selected flat-field
    # applied, recomputed on the fly — a validation view of the flat-field step
    # in isolation, before any background/top-hat subtraction).
    image_source: str = "corrected"
    #: The Stage the user had chosen when the Show choice left *As measured*, to put back when it returns. While Show is a
    #: plane or a projection the stage is forced to ``raw`` (Corrected and Flat-field images exist only as measured);
    #: ``None`` when no look-only view has displaced a stage. Session-only, and dropped by :meth:`clear_caches`.
    stage_before_look: str | None = None
    #: Whether this dataset's images are stacks, so the Z bar is worth showing (``dataset_dims.dataset_has_stacks``). Asked once
    #: per dataset, because answering it for a dataset with no recorded depth opens an image; ``None`` until asked.
    has_stacks: bool | None = None
    #: ``(kept, total)`` of ``dataset_dims.source_planes``: which acquired planes the dataset's files hold. Asked once per dataset
    #: (it reads the acquisition record); ``None`` until asked.
    source_planes: tuple | None = None
    #: The members (``ImgRef.full_path_str``) the Z step's worker has already decoded a plane of. The first decode of a field
    #: shows ``Loading planes…`` on the bar, and later steps in it do not.
    z_warm: set = field(default_factory=set)
    #: Which Z step's decode is the newest; a result that comes back for an older one is not drawn (a newer one will be).
    z_decode_seq: int = 0
    #: The bridges of the Z step's workers still running. A garbage-collected bridge never delivers, so they are held here.
    z_bridges: list = field(default_factory=list)
    #: Side views (an XZ strip under the image and a YZ strip to its right, cut at a crosshair): whether the page shows them, which
    #: of ``review.domain.side_views.MODES`` they cut by, whether the crosshair follows the focused cell, and where it is (an image
    #: pixel; ``None`` until the first click or follow, when it is the image's centre). ``side_followed_nid`` is the cell the
    #: crosshair last centred on, so a click that moves it is not undone by the next redraw. Session-only.
    side_views: bool = False
    side_mode: str = "cut"
    side_follow: bool = True
    side_x: int | None = None
    side_y: int | None = None
    side_followed_nid: int | None = None
    #: Whether the page is in its phone form (XZ strip only), which the strip control's declared form sets.
    side_phone: bool = False
    #: ``(key, stack, labels)``: the shown field's whole stack (``ZYX``) and its label volume (``None`` for a dataset of one mask
    #: per image), and the key they were read for. The bridges of the workers reading one (a garbage-collected bridge never
    #: delivers), the key a read is under way for, the ids of the included cells and the plane frame of the last refresh.
    side_data: tuple | None = None
    side_loading: object = None
    #: The key of a field whose stack would not decode (never read again until the field changes), and the side-views sentence of
    #: the last draw (the status line's first sentence while side views are shown).
    side_failed: object = None
    side_sentence: str = ""
    side_bridges: list = field(default_factory=list)
    side_included: frozenset | None = None
    #: ``(key, ids)``: the ids of the included cells over the whole label volume, for the strips (``side_included`` is those on the
    #: shown plane only, and a cell the cut passes through on other planes is not among them).
    side_volume_included: tuple | None = None
    side_zf: object = None
    #: The status line's text before the side-views sentence replaced its first sentence, so a click can say it again.
    side_base_text: str = ""
    # Per-(channel, flatfield-mode) cache of the recomputed mean-1 flat-field
    # field for the "flatfield" view, so the (possibly multi-image) estimate is
    # computed once per channel. Cleared on dataset load / rescan.
    flatfield_field_cache: dict = field(default_factory=dict)
    #: The cache keys whose field is being built on a worker, and the bridges of those workers (a garbage-collected bridge never
    #: delivers). The sentence the flat-field preview last put on the status line, so only that sentence is cleared.
    flatfield_building: set = field(default_factory=set)
    flatfield_bridges: list = field(default_factory=list)
    #: Who to call when a build ends: ``(generation, key)`` -> ``{owner: on_ready}`` (``collect.flatfield_field_async``). Keyed by
    #: the generation too, and so *not* cleared by :meth:`clear_caches`: a build a dataset load dropped still calls its waiters
    #: when it ends, so none is left waiting for a build no one will finish.
    flatfield_waiters: dict = field(default_factory=dict)
    flatfield_status: str = ""
    #: Bumped by :meth:`clear_caches` (a dataset load or rescan): a build that started before it lands on nothing.
    flatfield_generation: int = 0
    binary_mask: bool = False
    show_outline: bool = True
    #: Colour each excluded cell by the layer that removed it.
    #:
    #: Off by default: the overlay's normal job is to show what is kept, and a
    #: field of differently-coloured rejects is a diagnostic view rather than
    #: the working one. On, it is the only surface in the app that answers
    #: "why is this cell gone" — which matters most for the layers a click
    #: cannot undo, since the inclusion chokepoint is an AND and manual
    #: curation cannot out-vote a verdict column.
    show_exclusion_layers: bool = False
    boundary_color: tuple[int, int, int] = (255, 64, 64)
    selected_color: tuple[int, int, int] = (255, 230, 64)
    tint_color: tuple[int, int, int] = (255, 255, 255)

    def reset_view(self) -> None:
        """Return the canvas to the un-zoomed, un-panned home view."""
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0

    def reset_delete_scope(self) -> None:
        """Disarm the drag-delete scope back to "the displayed frame only".

        Called on a dataset swap alongside ``PreviewState.clear_caches`` — the
        well tokens in an armed scope belong to the plate that was loaded when
        it was armed, and silently carrying them into the next dataset is how a
        stray plate-wide delete happens.
        """
        self.delete_scope_wells = None
        self.delete_scope_fovs = None
        self.delete_scope_tps = None

    def clear_caches(self) -> None:
        """Drop the decoded-frame / include / threshold caches — call when the
        dataset or the cell-inclusion overrides change underneath them."""
        self.frame_cache = None
        self.include_cache.clear()
        self.threshold_map_cache.clear()
        self.size_class_cache.clear()
        self.flatfield_field_cache.clear()
        self.flatfield_building.clear()
        self.flatfield_generation += 1
        # The Stage the user chose before a plane or projection forced Raw is theirs: a dataset swap resets the Z view to
        # *As measured*, so it comes back with it rather than leaving the new dataset on a Raw nobody chose.
        if self.stage_before_look is not None:
            self.image_source = self.stage_before_look
        self.stage_before_look = None
        self.has_stacks = None
        self.source_planes = None
        self.z_warm.clear()
        self.side_data = None
        self.side_loading = None
        self.side_failed = None
        self.side_volume_included = None
        self.side_sentence = ""
        self.side_x = self.side_y = self.side_followed_nid = None


@dataclass
class PreviewState:
    """Image-preview panel state: the selected well, the decoded image maps,
    and the montage thumbnail list.

    ``fluor`` / ``overlay`` / ``mask`` map a ``(fov, tp)`` key to a decoded
    image reference for the preview panel.
    """

    selected_well: str | None = None
    fluor: dict = field(default_factory=dict)
    overlay: dict = field(default_factory=dict)
    mask: dict = field(default_factory=dict)
    # Top-hat (background-subtracted) fluorescence refs decoded alongside
    # ``fluor``; the Review Image "corrected" stage prefers these. Transient,
    # rebuilt on every ``update_preview`` — was the loose ``app._preview_tophat_fluor``.
    tophat_fluor: dict = field(default_factory=dict)
    # Re-entry guard for ``update_preview``: it drives the FOV combo, whose
    # signal handler re-enters the refresh path, which can re-enter here through
    # the channel / well callbacks. Was the loose ``app._update_preview_in_progress``.
    update_in_progress: bool = False

    def clear_caches(self) -> None:
        """Drop the decoded preview image maps — call on dataset swap so the
        panel never shows the previous dataset's pixels before the next
        ``update_preview`` redecodes."""
        self.fluor.clear()
        self.overlay.clear()
        self.mask.clear()
        self.tophat_fluor.clear()
