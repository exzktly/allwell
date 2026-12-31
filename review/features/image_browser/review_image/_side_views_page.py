"""Side views on the Segmentation page: the controls, the data they cut, and the canvas that replaces the image's while on.

The page's XY image is a ``QLabel`` pixmap in a scroll area (zoom, pan, hover, drag-delete). With **Side views** pressed in, that
scroll area gives way to one matplotlib canvas holding the same composed image (``base_rgb``, every outline the page draws),
an XZ strip under it and a YZ strip beside it (``review.core.side_views_figure``). The cuts are made by ``review.domain.side_views`` from the
field's whole stack, which is read off the UI thread (a stack is 90 MB a channel) and kept for as long as the field is shown.

What the page keeps, on ``ReviewImageState``: whether side views are on, the *Side views show* mode, whether the crosshair follows
the focused cell, and the crosshair. A click on the XY axes moves the crosshair; the shared Z bar's plane is the plane line; zoom
(the tool row's buttons and the wheel) narrows the shown region, centred on the crosshair, and the strips follow it.

Qt lives here and only here: the figure is pure matplotlib and the cuts are pure numpy.
"""

from __future__ import annotations

import logging
import re
import weakref
from dataclasses import dataclass

import numpy as np
import shiboken6
from PySide6.QtWidgets import QLabel

from core.safe import swallow
from review.core.side_views_load import weakly
from review.domain import side_views as sv
from review.features.image_browser.review_image import _view_3d_entry
from review.features.image_browser.review_image.collect import (
    flatfield_for_strips,
    review_build_include_map,
    review_resolve_image_refs,
)
from review.domain.z_view import ZRead  # noqa: F401  (the stack is read page by page through the decode door)
from ui import buttons
from widgets.canvas import set_hosted_visible

_logger = logging.getLogger("review")

#: The renderer's own functions this module calls (``shown_field``, ``focused_nucleus``, ``resolve_lut``, ``refresh``, ``zoom_step``),
#: handed over by :func:`bind` when the renderer is imported: the renderer imports this module, so this module cannot import it.
_HOOKS: dict = {}


def bind(**hooks) -> None:
    """Receive the renderer's functions this page calls (see :data:`_HOOKS`)."""
    _HOOKS.update(hooks)


BUTTON_KEY = "_review_image_side_btn"
MODE_KEY = "_review_image_side_mode"
NOTE_KEY = "_review_image_side_note"
ITEM_KEYS = ("_review_image_side_mode_item",)
CANVAS_KEY = "_review_image_side_canvas"

#: The page's first status sentence, which side views replace with their own (the rest of the line — an edit notice, a scan
#: shortfall — is kept).
_DEFAULT_SENTENCE = re.compile(r"^Showing channel .*? with included cell boundaries\.")

BUTTON_TIP = ("Show the XZ and YZ views through a crosshair: an XZ strip under the image and a YZ strip beside it. "
              "Click the image to move the crosshair.")


# ── building ─────────────────────────────────────────────────────────────────────────────────────────────────────

def build(ctx, *, inner_layout, image_canvas, tools_row, band, parent, binder, specs) -> None:
    """Build the page's side-views controls and canvas. *image_canvas* is the XY scroll area they replace while on; the side
    canvas goes in its place in *inner_layout* (just before it, so the Z bar stays directly under whichever is shown).
    *specs* are the page's band control specs (*Follow selected cell*), rendered into *band* and kept by *binder*."""
    from matplotlib.figure import Figure

    from review.domain.side_views import MODES
    from widgets import form_registry
    from widgets.canvas import make_canvas, scroll_host
    from ui.controls.build import render_band
    from widgets.labeled_combo import unlabelled

    reg = ctx.widgets
    ri = ctx.state.review_image

    btn = buttons.mode_tool("Side views", parent)
    btn.setToolTip(BUTTON_TIP)
    reg.register(BUTTON_KEY, btn)
    tools_row.add(btn)

    mode = unlabelled("Side views show", parent)
    for mode_id, text in MODES:
        mode.addItem(text, mode_id)
    mode_item = band.add_scope("Side views show", mode)
    mode_item.hide()
    reg.register(MODE_KEY, mode)

    render_band(band, specs, binder, registry=reg)         # Follow selected cell: shown by its spec while side views are on

    note = QLabel(sv.PHONE_NOTE, parent)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    note_item = band.add_scope("", note)
    note_item.hide()
    reg.register(NOTE_KEY, note_item)

    fig = Figure()
    canvas = make_canvas(fig, parent)
    inner_layout.insertWidget(inner_layout.indexOf(image_canvas), scroll_host(canvas, parent), 1)
    reg.register(CANVAS_KEY, canvas)

    reg.register(ITEM_KEYS[0], mode_item)
    # The 3-D view's button sits beside this one (the field in depth, in a window of its own), in a build that has it.
    _view_3d_entry.build(ctx, tools_row=tools_row, band=band, parent=parent)

    def toggled(on: bool) -> None:
        ri.side_views = bool(on)
        set_shown(ctx, bool(on))
        with swallow("Side views: redrawing after the button was pressed failed", level=logging.WARNING):
            _redraw_page(ctx)

    def mode_changed(_index: int) -> None:
        ri.side_mode = str(mode.currentData() or sv.CUT)
        with swallow("Side views: redrawing after the mode changed failed", level=logging.WARNING):
            redraw(ctx)

    # The form registry keys its callables weakly on ``note_item``, so the callable may hold neither it (its own key: the entry
    # would never be dropped) nor the context, which reaches it through the widget registry; either kept a closed shell alive
    # for the process (tests/test_a_closed_shell_is_freed.py).
    note_ref, ctx_ref = weakref.ref(note_item), weakly(ctx)

    def phone_form(phone: bool) -> None:
        held, live = note_ref(), ctx_ref()
        if held is None or live is None or not shiboken6.isValid(held):
            return
        state = live.state.review_image
        state.side_phone = bool(phone)
        held.setVisible(bool(phone) and state.side_views)
        if state.side_views:
            with swallow("Side views: redrawing for the phone form failed", level=logging.WARNING):
                redraw(live)

    btn.toggled.connect(toggled)
    mode.currentIndexChanged.connect(mode_changed)
    form_registry.register(note_item, phone_form, adapt_on_register=True)
    canvas.mpl_connect("button_press_event", lambda event: _on_click(ctx, event))
    canvas.mpl_connect("scroll_event", lambda event: _on_scroll(ctx, event))
    canvas.mpl_connect("resize_event", lambda _event: redraw(ctx))


#: The tools that act on the XY image's pixels; a click on the side-views canvas only moves the crosshair, so they are put out
#: of use (with the reason) while it is shown: Delete cell and Crop cells, each with its scope control.
LOCKED_TOOLS = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_delete_scope_btn", "_review_crop_scope_btn")
LOCK_REASON = "Not available while side views are shown."


def apply_tool_lock(ctx) -> None:
    """Grey :data:`LOCKED_TOOLS` with :data:`LOCK_REASON` while side views are shown. Called again by every refresh's
    ``set_cell_editing`` (which would otherwise re-enable them) and by :func:`set_shown`; when side views are off the tools
    go back to what the refresh decides, and the two scope controls are put back here."""
    on = ctx.state.review_image.side_views
    for name in LOCKED_TOOLS:
        btn = ctx.widgets.get_or_none(name)
        if btn is None or not shiboken6.isValid(btn):
            continue
        if on:
            if btn.property("enabledToolTip") is None:
                btn.setProperty("enabledToolTip", btn.toolTip())
            if btn.isCheckable() and btn.isChecked():
                btn.setChecked(False)
            btn.setProperty("sideLocked", True)
            btn.setEnabled(False)
            btn.setToolTip(LOCK_REASON)
        elif btn.property("sideLocked"):
            btn.setProperty("sideLocked", False)
            btn.setEnabled(True)
            base = btn.property("enabledToolTip")
            btn.setToolTip(base if base is not None else "")


def is_shown(ctx) -> bool:
    """Whether the side-views canvas is on screen in the image's place."""
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    return canvas is not None and shiboken6.isValid(canvas) and canvas.isVisible()


def set_shown(ctx, on: bool) -> None:
    """Show the side-views canvas and its two controls in place of the XY image's scroll area (*on*), or put the image back."""
    reg = ctx.widgets
    for key in ITEM_KEYS:
        item = reg.get_or_none(key)
        if item is not None and shiboken6.isValid(item):
            item.setVisible(on)
    canvas = reg.get_or_none(CANVAS_KEY)
    if canvas is not None and shiboken6.isValid(canvas):
        set_hosted_visible(canvas, on)
    image = ctx.runtime.review_image.canvas
    if image is not None and shiboken6.isValid(image):
        image.setVisible(not on)
    note = reg.get_or_none(NOTE_KEY)
    if note is not None and shiboken6.isValid(note):
        note.setVisible(on and ctx.state.review_image.side_phone)
    binder = reg.get_or_none("_review_image_binder")
    if binder is not None:
        binder.refresh()                   # Follow selected cell is offered while the side views are shown
    apply_tool_lock(ctx)


def follow_changed(ctx, on: bool) -> None:
    """*Follow selected cell* was set (:class:`~review.features.preview.controls.ReviewImageStore` writes it)."""
    ri = ctx.state.review_image
    ri.side_follow = bool(on)
    ri.side_followed_nid = None            # the next redraw centres on the focused cell
    with swallow("Side views: redrawing after Follow changed failed", level=logging.WARNING):
        redraw(ctx)


# ── the controls follow the field ────────────────────────────────────────────────────────────────────────────────

def sync(ctx, zf) -> None:
    """Keep the button's state to what the shown field allows (called with each refresh's :class:`~display_view.ZFrame`): no button for
    a dataset of 2-D images, a disabled one with the Z bar's sentence for a field of one plane."""
    from review.core.z_bar_view import ONE_PLANE

    ri = ctx.state.review_image
    ri.side_zf = zf
    _view_3d_entry.sync(ctx, zf)
    btn = ctx.widgets.get_or_none(BUTTON_KEY)
    if btn is None or not shiboken6.isValid(btn):
        return
    tools_row = ctx.widgets.get_or_none("_review_image_tools_row")
    if tools_row is not None:
        tools_row.set_offered(btn, bool(zf.stacks))
    one_plane = bool(zf.stacks) and zf.depth <= 1
    btn.setEnabled(bool(zf.stacks) and not one_plane)
    btn.setToolTip(ONE_PLANE if one_plane else BUTTON_TIP)
    if (not zf.stacks or one_plane) and btn.isChecked():
        # A field with nothing to cut shows the plain image. Not through the button's signal: this runs inside a refresh.
        ri.side_views = False
        blocked = btn.blockSignals(True)
        btn.setChecked(False)
        btn.blockSignals(blocked)
        set_shown(ctx, False)


# ── the data ─────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Fields:
    """What the strips are cut from: the shown frame (``well``, ``fov``, ``tp``), the stack member (``stack_ref``) and the label
    member (``mask_ref``), whether the stack is the raw member (``raw``), whether that is a shortfall against the Stage the user
    chose (``raw_note``: the Stage asks for the corrected image and the run kept none that holds these planes), whether the run
    did keep a corrected stack, of fewer planes than the raw member (``partial``: a Z range or a stride, whose corrected stack holds
    the measured planes only, so the note says that and not that there is none), and the image channel the stack is of
    (``channel``, the page's, or the 3-D view's own choice)."""

    well: str
    fov: str
    tp: str
    stack_ref: object
    mask_ref: object
    raw: bool
    raw_note: bool
    channel: str = ""
    partial: bool = False

    @property
    def raw_strips(self) -> str:
        """The note for strips that are the raw planes against the Stage the user chose (``""`` when they are not)."""
        return sv.raw_strips_note(self.raw_note, self.partial)


def _fields(ctx) -> _Fields | None:
    """The frame to cut, ``None`` when there is none.

    The strips follow the Stage: the stack read is the one the XY image is read from, the Stage's own stack where it holds the
    same planes as the raw member (a run that wrote a corrected stack), else the raw member. Where that is the raw member while
    the Stage the user chose is the corrected image (a projection, a one-plane or strided run, a run that kept no corrected stack)
    the strips say so (:data:`~review.domain.side_views.RAW_STRIPS`). ``None`` too when the page's Z frame was resolved for
    another frame or channel than the one shown (``ZFrame.field``): its raw member is that frame's, not this one's."""
    ri = ctx.state.review_image
    zf = ri.side_zf
    shown = _HOOKS["shown_field"](ctx)
    if shown is None or zf is None or zf.raw_ref is None or zf.depth <= 1:
        return None
    well, fov, tp = shown
    active = str(ctx.state.channel.active_image_channel or "").strip().lower()
    if getattr(zf, "field", None) != (str(well), str(fov), str(tp), active):
        return None                     # the Z frame is an earlier field's: this one's refresh stopped before it was resolved
    fluor_ref, mask_ref = review_resolve_image_refs(ctx, fov_raw=fov, tp_raw=tp)
    return _fields_from(ctx, well, fov, tp, zf.raw_ref, fluor_ref, mask_ref, zf.depth, str(ctx.state.channel.active_image_channel or ""))


def _fields_from(ctx, well: str, fov: str, tp: str, raw_ref, fluor_ref, mask_ref, depth: int, channel: str) -> _Fields:
    """The :class:`_Fields` of a frame whose raw member (*raw_ref*, of *depth* planes), Stage member (*fluor_ref*) and label member
    are resolved: the strips and the 3-D view read the Stage's own stack where it holds the same planes as the raw member."""
    from review.data.image_repository import ImageRepository

    ri = ctx.state.review_image
    pages = ImageRepository.page_count(fluor_ref) if fluor_ref is not None else 0
    stage = fluor_ref is not None and pages == depth
    stack_ref = fluor_ref if stage else raw_ref
    raw = getattr(stack_ref, "full_path_str", None) == getattr(raw_ref, "full_path_str", None)
    chosen = ri.stage_before_look or ri.image_source        # a projection or plane forces Raw, remembering what was chosen
    partial = fluor_ref is not None and 1 < pages < depth and getattr(fluor_ref, "full_path_str", None) != getattr(
        raw_ref, "full_path_str", None)
    return _Fields(well, fov, tp, stack_ref, mask_ref, raw, raw and chosen == "corrected", channel, partial)


def _fields_for_channel(ctx, well: str, fov: str, tp: str, channel: str) -> _Fields | None:
    """:func:`_fields` for another image channel of the same frame (the 3-D view's own *Channel* choice): the channel's images are
    listed as the page lists them (``ImageRepository.images_for_well``), then resolved by the same Stage rule as
    ``review_resolve_image_refs``. ``None`` when the channel has no member of two or more planes for the frame."""
    from review.core.ui_helpers import norm_timepoint
    from review.data.image_repository import ImageRepository
    from review.data.image_resolver import resolve_ref_by_fov_tp

    state = ctx.state
    fluor, _overlay, mask, tophat = state.images.images_for_well(well, str(channel).strip().lower())

    def find(refs):
        return resolve_ref_by_fov_tp(refs, fov_raw=fov, tp_raw=tp, norm_timepoint=lambda t: norm_timepoint(ctx, t))

    raw_ref = find(fluor)
    depth = ImageRepository.page_count(raw_ref) if raw_ref is not None else 0
    if raw_ref is None or depth <= 1:
        return None
    primary, fallback = (fluor, tophat) if state.review_image.image_source in ("raw", "flatfield") else (tophat, fluor)
    fluor_ref = find(primary) or find(fallback)
    return _fields_from(ctx, well, fov, tp, raw_ref, fluor_ref, find(mask), depth, str(channel))


def _flat_plan(ctx, f: _Fields, on_ready=None, owner=None) -> tuple:
    """``(token, field, estimate, pending)`` of the flat-field the strips divide out: only on the flat-field Stage, and only of
    the raw member (what the XY image divides). Anything else is ``(None, None, False, False)``. While the field is being built,
    *on_ready* is registered as *owner*'s waiter (``collect.flatfield_field_async``) and runs when the build lands; by default
    that is the page's own redraw, as ``"page.strips"``."""
    if ctx.state.review_image.image_source != "flatfield" or not f.raw:
        return None, None, False, False
    channel = f.channel or str(ctx.state.channel.active_image_channel or "")
    if on_ready is None:
        on_ready, owner = (lambda: _on_flat_ready(ctx)), "page.strips"
    return flatfield_for_strips(ctx, channel, f.tp, f.well, on_ready, owner, stack_ref=f.stack_ref,
                                measured=_measured_read(ctx, f, channel))


def _measured_read(ctx, f: _Fields, channel: str) -> ZRead | None | bool:
    """The read of the frame the run measured this field on (``frame_load.read_for_field`` under ``ZView.MEASURED``), whose
    Gaussian estimate is the field a run other than a whole volume divided the field by; ``False`` when a best-focus field has no
    recorded plane (the measured view then shows no frame, so no strips are drawn to divide). ``None`` for a whole volume, whose field is the stack's own (Q209) and needs no frame named."""
    from review.data.frame_load import base_channel, read_for_field
    from review.data.volume_mask import is_volume
    from review.domain.z_view import ZView

    if is_volume(ctx):
        return None
    return read_for_field(ctx, ZView.MEASURED, f.well, base_channel(channel.upper()).strip().lower(), f.tp, f.fov)


def _flat_failure(ctx, flat: tuple) -> str:
    """Why the flat-field of *flat* (a :func:`_flat_plan`) could not be built, ``""`` when it was, or none was asked for. A failed
    build is cached as ``(None, reason)`` under the token's key, and the planes are then drawn as read."""
    token, field, estimate, pending = flat
    if not token or token[0] != "field" or field is not None or estimate or pending:
        return ""
    entry = ctx.state.review_image.flatfield_field_cache.get(token[1])
    return str(entry[1] or "") if entry else ""


def _on_flat_ready(ctx) -> None:
    """The flat-field the strips wait for was built: draw them."""
    if ctx.state.review_image.side_views:
        _redraw_page(ctx)


def _key(ctx, f: _Fields, flat_token) -> tuple:
    from review.data.image_discovery import source_stamp
    from review.data.mask_source import mask_signature
    from review.data.volume_mask import is_volume

    volume = is_volume(ctx) and f.mask_ref is not None
    return (getattr(f.stack_ref, "full_path_str", id(f.stack_ref)), source_stamp(f.stack_ref),
            (getattr(f.mask_ref, "full_path_str", id(f.mask_ref)), source_stamp(f.mask_ref), mask_signature(ctx, f.well)) if volume else None,
            f.well, f.fov, f.tp, flat_token)


def _assemble(ctx, f: _Fields, volume: bool, flat: tuple) -> tuple | None:
    """Worker thread: ``(stack, labels, ids, note)`` of the field, every page decoded through the decode door, stacked and (on the
    flat-field Stage) flat-fielded, so the UI thread only draws. ``None`` when the stack does not decode; ``labels`` is ``None`` for
    a dataset of one mask per image. A whole-volume run's labels are placed on the stack's pages by acquisition plane
    (``volume_mask.placed_on_stack``: a run with a Z range or a stride measured fewer planes than the raw member holds); where they
    cannot be, ``labels`` is ``None`` and ``note`` says why (``""`` otherwise). ``ids`` is the sorted distinct ids of the label volume
    (``None`` with no labels), found here because a pass over every voxel is a freeze on the UI thread."""
    from review.data import volume_mask
    from review.data.frame_load import field_stack

    stack = field_stack(f.stack_ref)
    if stack is None:
        return None
    stack = sv.flatfielded(stack, flat[1], flat[2])
    labels, note = None, ""
    if volume:
        found = volume_mask.label_stack(ctx, f.mask_ref, f.well, f.fov, f.tp)
        labels, note = volume_mask.placed_on_stack(ctx, found, f.mask_ref, stack, f.stack_ref)
    return stack, labels, (np.unique(labels) if labels is not None else None), note


def reader(ctx):
    """The page's one stack reader (``review.core.side_views_load.StackReader``, made on first use: the state module holds it as an
    object and imports nothing)."""
    from review.core.side_views_load import StackReader

    ri = ctx.state.review_image
    if ri.side_reader is None:
        ri.side_reader = StackReader()
    return ri.side_reader


def _data(ctx, f: _Fields) -> tuple | str | None:
    """``(stack, labels, ids)`` for the shown field when they are read; a sentence (:data:`~review.domain.side_views.READING`, ``UNREADABLE``)
    saying why not while they are being read or cannot be. The shared reader starts a read once per key, at most one at a time, and
    remembers a failure, so the redraw a read ends with finds the result and starts nothing."""
    from review.data import volume_mask

    flat = _flat_plan(ctx, f)
    if flat[3]:
        return sv.READING                               # the flat-field is being built (it redraws when it lands)
    key = _key(ctx, f, flat[0])
    volume = volume_mask.is_volume(ctx) and f.mask_ref is not None

    def landed() -> None:
        if ctx.state.review_image.side_views:
            _redraw_page(ctx)

    return reader(ctx).get(key, lambda: _assemble(ctx, f, volume, flat), landed)


@dataclass(frozen=True)
class StackSource:
    """What another viewer needs to read the shown field's whole stack the way the strips do (the ``image_browser.stack_source``
    service, which the 3-D view calls): the frame, the stack and label members, whether the run made whole-volume masks
    (``volume``), the page's channel, its brightness window (``lut``) and tint, and the focused cell when it is in this field."""

    well: str
    fov: str
    tp: str
    stack_ref: object
    mask_ref: object
    volume: bool
    channel: str
    lut: tuple
    tint: tuple
    focused: int | None
    fields: _Fields

    @property
    def raw_note(self) -> bool:
        """Whether the stack is the raw member while the Stage the user chose is the corrected image (the strips' RAW_STRIPS note)."""
        return self.fields.raw_note


#: What :func:`_assemble` is given when no flat-field is divided out.
NO_FLAT = (None, None, False, False)


def stack_source(ctx, channel: str | None = None, frame: tuple | None = None) -> StackSource | None:
    """A field as a :class:`StackSource`: the one the Segmentation page shows, or *frame* ``(well, fov, tp)`` (the 3-D view's own
    field, which stays put while the page moves on), in the page's channel or *channel*. ``None`` when that channel has no stack
    of two or more planes for the frame. Runs on the GUI thread and decodes nothing.

    The page's channel on the page's own frame is read as the page reads it (its Z bar's frame, its brightness window, its tint;
    with no image drawn yet, ``(0, 0)``, the data's own range).
    Any other channel or frame is resolved by the page's listing rule (:func:`_fields_for_channel`) and drawn in that channel's
    own saved brightness window (else ``(0, 0)``, which the 3-D view reads as the data's own range) and its own saved colour
    (``ImageViewState.get_tint``, else white): never the page channel's colour, which would paint mCherry in GFP's green."""
    from review.core.cell_focus import focused_nucleus_in
    from review.data import volume_mask

    active = str(ctx.state.channel.active_image_channel or "")
    chan = str(channel) if channel else active
    shown = _HOOKS["shown_field"](ctx)
    at = tuple(str(part) for part in frame) if frame is not None else (tuple(str(p) for p in shown) if shown else None)
    page = chan.strip().lower() == active.strip().lower() and shown is not None and at == tuple(str(p) for p in shown)
    if page:
        f = _fields(ctx)
    else:
        f = _fields_for_channel(ctx, *at, chan) if at is not None else None
    if f is None:
        return None
    ri = ctx.state.review_image
    view = ctx.state.image_view
    if page:
        arr = ri.last_fluor_arr
        lut = _HOOKS["resolve_lut"](ctx, arr) if arr is not None else (0.0, 0.0)     # no image drawn: the data's own range
        tint = tuple(ri.tint_color)
        focused = _HOOKS["focused_nucleus"](ctx)
    else:
        saved = view.get_lut(chan)
        lut = saved if saved is not None and saved[1] > saved[0] else (0.0, 0.0)
        tint = tuple(view.get_tint(chan) or (255, 255, 255))
        focused = focused_nucleus_in(ctx, f.well, f.fov, f.tp)
    return StackSource(f.well, f.fov, f.tp, f.stack_ref, f.mask_ref, volume_mask.is_volume(ctx) and f.mask_ref is not None,
                       active if page else chan, tuple(lut), tint, focused, f)


def flat_plan(ctx, src: StackSource, on_ready=None, owner=None) -> tuple:
    """The ``image_browser.flat_plan`` service, GUI thread: ``(flat, failure)`` for *src* — *flat* is what :func:`read_stack` divides
    out (``(token, field, estimate, pending)``, :data:`NO_FLAT` off the flat-field Stage), *failure* the reason a flat-field
    build failed (``""`` when it did not). While ``flat[3]`` (pending) is true the field is being built: *on_ready* is then
    registered under *owner* and called once when the build lands (``collect.flatfield_field_async``), and the caller asks
    again."""
    flat = _flat_plan(ctx, src.fields, on_ready, owner)
    return flat, _flat_failure(ctx, flat)


def read_stack(ctx, src: StackSource, flat: tuple = NO_FLAT) -> tuple | None:
    """Worker thread: ``(stack, labels, ids)`` of *src*, read exactly as the strips read theirs (:func:`_assemble`: the labels placed
    on the stack's planes), with *flat* (:func:`flat_plan`'s) divided out on the flat-field Stage so the 3-D view draws the pixels the
    XY image shows. Labels that cannot be placed are ``None``, which the 3-D view says as masks it could not use."""
    found = _assemble(ctx, src.fields, src.volume, flat)
    return None if found is None else found[:3]


def included_ids(ctx, src: StackSource, ids) -> frozenset:
    """GUI thread: which of the label volume's *ids* are included cells, by the verdicts the page's overlay and the strips use
    (``review_build_include_map``)."""
    found = review_build_include_map(ctx, ids, src.well, src.fov, src.tp)
    return frozenset(int(nid) for nid, inc in found.items() if inc)


def wait_for_reads(ctx, timeout_s: float = 10.0) -> None:
    """Let the reads under way land (a read that outlives its page reads files that are gone). For a page's teardown."""
    ri = ctx.state.review_image
    if ri.side_reader is not None:
        ri.side_reader.wait(timeout_s)


# ── drawing ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _plane(ctx, depth: int) -> int | None:
    """The page of the stack the Z bar shows: the chosen plane, else the plane the run measured this field on."""
    ri = ctx.state.review_image
    view = ctx.state.image_view.z_view
    index = view.plane_index if view.kind == "plane" else getattr(ri.side_zf, "measured_index", None)
    return None if index is None else max(0, min(depth - 1, int(index)))


def _inputs(ctx) -> tuple | None:
    """``(SideInputs, Region)`` for the shown frame, or ``None`` when the image is not drawn or the stack is not read (yet)."""
    from review.core.side_views_figure import SideInputs
    from review.data.dataset_dims import dataset_scale, source_planes

    ri = ctx.state.review_image
    rt = ctx.runtime.review_image
    rgb = rt.base_rgb
    if rgb is None or not ri.side_views:
        return None
    h, w = rgb.shape[:2]
    message = sv.uneven_planes(source_planes(ctx)[0])
    fields = None if message else _fields(ctx)
    data = _data(ctx, fields) if fields is not None else None
    if isinstance(data, str):
        message, data = data, None
    stack, labels, ids, labels_note = data if data is not None else (None, None, None, "")
    if stack is not None and stack.shape[1:] != (h, w):
        stack, labels, ids, message = None, None, None, sv.MISMATCH  # not this image's stack (a nanowell montage): nothing to cut
    included = ri.side_included
    if labels is not None and fields is not None:
        included = _volume_included(ctx, fields, ids)
    sel = _HOOKS["focused_nucleus"](ctx)
    _follow(ctx, sel, labels, getattr(rt.label, "_mask_arr", None))
    x, y = sv.clamp_point(ri.side_x if ri.side_x is not None else w // 2, ri.side_y if ri.side_y is not None else h // 2, w, h)
    region = sv.visible_region(w, h, ri.zoom, (x, y))
    um_px, um_plane = dataset_scale(ctx)
    cuts = None
    depth = 1
    if stack is not None:
        depth = stack.shape[0]
        cuts = sv.side_cuts(stack, x, y, region, ri.side_mode, labels)
    zf = ri.side_zf
    arr = ri.last_fluor_arr
    lut = _HOOKS["resolve_lut"](ctx, arr) if arr is not None else (0.0, 1.0)
    inp = SideInputs(rgb=rgb, cuts=cuts, depth=depth, plane=_plane(ctx, depth) if cuts is not None else None,
                     plane_numbers=getattr(zf, "numbers", None), aspect=sv.plane_aspect(um_px, um_plane), um_per_plane=um_plane,
                     um_per_px=um_px, lut=lut, tint=ri.tint_color, included=included, focused=sel, phone=ri.side_phone,
                     note=sv.notes(fields.raw_strips, labels_note) if cuts is not None and fields is not None else "", message=message)
    return inp, region


def _volume_included(ctx, f: _Fields, ids) -> frozenset:
    """The ids of the included cells over the whole label volume. The page's own map is built from the shown plane's labels, so a
    cell the cut passes through on other planes would be missing from it and not outlined in a strip; the same verdicts
    (``review_build_include_map``, one derivation for the overlay and the readout) are asked of every id of the volume (found on the
    worker, so no pass over its voxels is made here), once per
    field and edit."""
    ri = ctx.state.review_image
    held = ri.side_reader.data if ri.side_reader is not None else None
    key = (held[0] if held is not None else None, ri.override_version)
    if ri.side_volume_included is not None and ri.side_volume_included[0] == key:
        return ri.side_volume_included[1]
    found = review_build_include_map(ctx, ids, f.well, f.fov, f.tp)
    ids = frozenset(int(nid) for nid, inc in found.items() if inc)
    ri.side_volume_included = (key, ids)
    return ids


def _follow(ctx, sel, labels, mask2d) -> None:
    """Centre the crosshair on the focused cell the first time it is the focused one (and when Follow is switched on again), so a
    click that moves the crosshair elsewhere is not undone by the redraw that follows it."""
    ri = ctx.state.review_image
    if not ri.side_follow or sel is None:
        if sel is None:
            ri.side_followed_nid = None
        return
    if ri.side_followed_nid == sel:
        return
    source = labels if labels is not None else mask2d
    centre = sv.cell_centre(source, int(sel)) if source is not None else None
    if centre is None:
        return
    ri.side_x, ri.side_y = centre
    ri.side_followed_nid = int(sel)


def redraw(ctx) -> dict | None:
    """Draw the side-views figure from the page's current image and state, and say it on the status line. Returns what the
    figure drew (``review.core.side_views_figure.draw_side_views``), ``None`` when side views are off or there is nothing to draw."""
    from review.core.side_views_canvas import hold_readable
    from review.core.side_views_figure import draw_side_views

    ri = ctx.state.review_image
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    if not ri.side_views or canvas is None or not shiboken6.isValid(canvas):
        return None
    ri.side_sentence = ""
    made = _inputs(ctx)
    if made is None:
        return None
    inp, region = made
    hold_readable(canvas, inp, region)
    fig = canvas.figure
    drawn = draw_side_views(fig, inp, region)
    canvas.draw_idle()
    canvas._side_drawn = drawn
    canvas._side_inputs = inp
    _say(ctx, inp)
    return drawn


def _redraw_page(ctx) -> None:
    """Everything a change of mode or field needs: the page's own redraw, which composes the image and calls back here. The view
    (zoom, pan) is kept: the redraw is not a new frame."""
    ctx.state.review_image.preserve_view_on_refresh = True
    _HOOKS["refresh"](ctx)


def _say(ctx, inp) -> None:
    """Put the side-views sentence (the cuts' status line, or the reason there are none) on the page's status line, and keep it
    for :func:`say`."""
    ri = ctx.state.review_image
    ri.side_sentence = inp.message if inp.cuts is None else " ".join(filter(None, (sv.status_line(inp.cuts), inp.note)))
    status = ctx.widgets.get_or_none("_review_image_status")
    if status is None or not ri.side_sentence:
        return
    status.setText(replace_sentence(ri.side_sentence, ri.side_base_text or status.text()))


def replace_sentence(side: str, base: str) -> str:
    """*base*, the page's status text, with its first sentence (``Showing channel GFP with included cell boundaries.``) replaced by
    *side*; the rest (a highlighted nucleus, an edit notice, a scan shortfall) stays. A text that does not open with that sentence
    (an unavailable binary mask, an unmeasured plane) is kept whole after *side*, because it says something the picture alone does
    not."""
    if _DEFAULT_SENTENCE.match(base or ""):
        return _DEFAULT_SENTENCE.sub(side, base, count=1)
    return f"{side}  {base}" if base else side


def say(ctx, text: str) -> str:
    """The status text the page should show for *text* (what it was about to show): *text* itself with side views off or not
    drawn yet, else :func:`replace_sentence` of the side-views sentence of the last draw. Remembers *text* so a click can say it
    again."""
    ri = ctx.state.review_image
    ri.side_base_text = text
    if not ri.side_views or not ri.side_sentence:
        return text
    return replace_sentence(ri.side_sentence, text)


# ── the pointer ──────────────────────────────────────────────────────────────────────────────────────────────────

def _on_click(ctx, event) -> None:
    """A click on the XY axes moves the crosshair there."""
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    drawn = getattr(canvas, "_side_drawn", None)
    if drawn is None or event.inaxes is not drawn["xy"] or event.xdata is None or event.ydata is None:
        return
    ri = ctx.state.review_image
    rgb = ctx.runtime.review_image.base_rgb
    if rgb is None:
        return
    h, w = rgb.shape[:2]
    ri.side_x, ri.side_y = sv.clamp_point(event.xdata + 0.5, event.ydata + 0.5, w, h)
    redraw(ctx)


def _on_scroll(ctx, event) -> None:
    if event.button in ("up", "down"):
        _HOOKS["zoom_step"](ctx, +1 if event.button == "up" else -1)
