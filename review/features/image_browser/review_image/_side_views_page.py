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

import shiboken6
from PySide6.QtWidgets import QCheckBox, QLabel

from core.safe import swallow
from review.domain import side_views as sv
from review.features.image_browser.review_image.collect import review_resolve_image_refs
from review.domain.z_view import ZRead  # noqa: F401  (the stack is read page by page through the decode door)
from ui import buttons

_logger = logging.getLogger("review")

#: The renderer's own functions this module calls (``shown_field``, ``focused_nucleus``, ``resolve_lut``, ``refresh``, ``zoom_step``),
#: handed over by :func:`bind` when the renderer is imported: the renderer imports this module, so this module cannot import it.
_HOOKS: dict = {}


def bind(**hooks) -> None:
    """Receive the renderer's functions this page calls (see :data:`_HOOKS`)."""
    _HOOKS.update(hooks)


BUTTON_KEY = "_review_image_side_btn"
MODE_KEY = "_review_image_side_mode"
FOLLOW_KEY = "_review_image_side_follow"
NOTE_KEY = "_review_image_side_note"
ITEM_KEYS = ("_review_image_side_mode_item", "_review_image_side_follow_item")
CANVAS_KEY = "_review_image_side_canvas"

#: The page's first status sentence, which side views replace with their own (the rest of the line — an edit notice, a scan
#: shortfall — is kept).
_DEFAULT_SENTENCE = re.compile(r"^Showing channel .*? with included cell boundaries\.")

BUTTON_TIP = ("Show the XZ and YZ views through a crosshair: an XZ strip under the image and a YZ strip beside it. "
              "Click the image to move the crosshair.")
FOLLOW_TIP = "Put the crosshair on the cell you select (a click in the Cell Browser, a plot or the table)."


# ── building ─────────────────────────────────────────────────────────────────────────────────────────────────────

def build(ctx, *, inner_layout, image_canvas, tools_row, band, parent) -> None:
    """Build the page's side-views controls and canvas. *image_canvas* is the XY scroll area they replace while on; the side
    canvas goes in its place in *inner_layout* (just before it, so the Z bar stays directly under whichever is shown)."""
    from matplotlib.figure import Figure

    from review.domain.side_views import MODES
    from widgets import form_registry
    from widgets.canvas import make_canvas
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

    follow = QCheckBox("Follow selected cell", parent)
    follow.setChecked(ri.side_follow)
    follow.setToolTip(FOLLOW_TIP)
    follow_item = band.add_scope("", follow)
    follow_item.hide()
    reg.register(FOLLOW_KEY, follow)

    note = QLabel(sv.PHONE_NOTE, parent)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    note_item = band.add_scope("", note)
    note_item.hide()
    reg.register(NOTE_KEY, note_item)

    fig = Figure()
    canvas = make_canvas(fig, parent)
    canvas.hide()
    inner_layout.insertWidget(inner_layout.indexOf(image_canvas), canvas, 1)
    reg.register(CANVAS_KEY, canvas)

    reg.register(ITEM_KEYS[0], mode_item)
    reg.register(ITEM_KEYS[1], follow_item)

    def toggled(on: bool) -> None:
        ri.side_views = bool(on)
        set_shown(ctx, bool(on))
        with swallow("Side views: redrawing after the button was pressed failed", level=logging.WARNING):
            _redraw_page(ctx)

    def mode_changed(_index: int) -> None:
        ri.side_mode = str(mode.currentData() or sv.CUT)
        with swallow("Side views: redrawing after the mode changed failed", level=logging.WARNING):
            redraw(ctx)

    def follow_changed(on: bool) -> None:
        ri.side_follow = bool(on)
        ri.side_followed_nid = None            # the next redraw centres on the focused cell
        with swallow("Side views: redrawing after Follow changed failed", level=logging.WARNING):
            redraw(ctx)

    def phone_form(phone: bool) -> None:
        ri.side_phone = bool(phone)
        note_item.setVisible(bool(phone) and ri.side_views)
        if ri.side_views:
            with swallow("Side views: redrawing for the phone form failed", level=logging.WARNING):
                redraw(ctx)

    btn.toggled.connect(toggled)
    mode.currentIndexChanged.connect(mode_changed)
    follow.toggled.connect(follow_changed)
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
        canvas.setVisible(on)
    image = ctx.runtime.review_image.canvas
    if image is not None and shiboken6.isValid(image):
        image.setVisible(not on)
    note = reg.get_or_none(NOTE_KEY)
    if note is not None and shiboken6.isValid(note):
        note.setVisible(on and ctx.state.review_image.side_phone)
    apply_tool_lock(ctx)


# ── the controls follow the field ────────────────────────────────────────────────────────────────────────────────

def sync(ctx, zf) -> None:
    """Keep the button's state to what the shown field allows (called with each refresh's :class:`~renderer.ZFrame`): no button for
    a dataset of 2-D images, a disabled one with the Z bar's sentence for a field of one plane."""
    from review.core.z_bar_view import ONE_PLANE

    ri = ctx.state.review_image
    ri.side_zf = zf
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

def _fields(ctx) -> tuple | None:
    """``(well, fov, tp, stack_ref, mask_ref)`` of the shown frame, ``None`` when there is none to cut.

    *stack_ref* is the member the strips are cut from, the one the XY image is read from: the Stage's own stack where it holds
    the same planes as the raw member (a run that wrote a corrected stack), else the raw member."""
    from review.data.image_repository import ImageRepository

    zf = ctx.state.review_image.side_zf
    shown = _HOOKS["shown_field"](ctx)
    if shown is None or zf is None or zf.raw_ref is None or zf.depth <= 1:
        return None
    well, fov, tp = shown
    fluor_ref, mask_ref = review_resolve_image_refs(ctx, fov_raw=fov, tp_raw=tp)
    stage = fluor_ref is not None and ImageRepository.page_count(fluor_ref) == zf.depth
    return well, fov, tp, fluor_ref if stage else zf.raw_ref, mask_ref


def _key(ctx, well, fov, tp, stack_ref, mask_ref) -> tuple:
    from review.data.image_discovery import source_stamp
    from review.data.mask_source import mask_signature
    from review.data.volume_mask import is_volume

    volume = is_volume(ctx) and mask_ref is not None
    return (getattr(stack_ref, "full_path_str", id(stack_ref)), source_stamp(stack_ref),
            (getattr(mask_ref, "full_path_str", id(mask_ref)), source_stamp(mask_ref), mask_signature(ctx, well)) if volume else None,
            well, fov, tp)


def _assemble(ctx, stack_ref, mask_ref, volume: bool, well, fov, tp) -> tuple | None:
    """Worker thread: ``(stack, labels)`` of the field, every page decoded through the decode door and stacked, so the UI thread
    only draws. ``None`` when the stack does not decode; ``labels`` is ``None`` for a dataset of one mask per image."""
    from review.data import volume_mask
    from review.data.frame_load import field_stack

    stack = field_stack(stack_ref)
    if stack is None:
        return None
    labels = None
    if volume:
        found = volume_mask.label_stack(ctx, mask_ref, well, fov, tp)
        labels = found[0] if found is not None else None
    return stack, labels


def _data(ctx) -> tuple | str | None:
    """``(stack, labels)`` for the shown field when they are read; a sentence (:data:`~review.domain.side_views.READING`, ``UNREADABLE``)
    saying why not while they are being read or cannot be; ``None`` when there is no field to cut. A read is started once per
    key: the redraw it ends with finds the result (or the failure, remembered in ``side_failed``) and starts nothing."""
    from core.worker_bridge import run_off_thread
    from review.data import volume_mask

    ri = ctx.state.review_image
    fields = _fields(ctx)
    if fields is None:
        return None
    well, fov, tp, stack_ref, mask_ref = fields
    key = _key(ctx, well, fov, tp, stack_ref, mask_ref)
    if ri.side_data is not None and ri.side_data[0] == key:
        return ri.side_data[1], ri.side_data[2]
    if ri.side_failed == key:
        return sv.UNREADABLE
    if ri.side_loading == key:
        return sv.READING
    volume = volume_mask.is_volume(ctx) and mask_ref is not None
    ri.side_loading = key
    bridge = None

    def landed(result=None) -> None:
        if bridge in ri.side_bridges:
            ri.side_bridges.remove(bridge)
        if ri.side_loading != key:
            return                                      # another field is shown now: this one is not drawn
        ri.side_loading = None
        if isinstance(result, tuple):
            ri.side_data = (key, result[0], result[1])
        else:
            if isinstance(result, str):
                _logger.warning("Side views: reading the stack failed: %s", result)
            ri.side_failed = key                        # not read again until the field (the key) changes
        if ri.side_views:
            _redraw_page(ctx)

    bridge = run_off_thread(lambda: _assemble(ctx, stack_ref, mask_ref, volume, well, fov, tp), on_done=landed, on_failed=landed)
    ri.side_bridges.append(bridge)
    return sv.READING


def wait_for_reads(ctx, timeout_s: float = 10.0) -> None:
    """Let the reads under way land (a read that outlives its page reads files that are gone). For a page's teardown."""
    import time

    from PySide6.QtWidgets import QApplication

    ri = ctx.state.review_image
    end = time.monotonic() + timeout_s
    while ri.side_bridges and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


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
    data = None if message else _data(ctx)
    if isinstance(data, str):
        message, data = data, None
    stack, labels = data if data is not None else (None, None)
    if stack is not None and stack.shape[1:] != (h, w):
        stack, labels, message = None, None, sv.MISMATCH  # not this image's stack (a nanowell montage): nothing to cut
    if labels is not None and labels.shape != stack.shape:
        labels = None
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
                     lut=lut, tint=ri.tint_color, included=ri.side_included, focused=sel, phone=ri.side_phone, message=message)
    return inp, region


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
    ri.side_sentence = inp.message if inp.cuts is None else sv.status_line(inp.cuts)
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
