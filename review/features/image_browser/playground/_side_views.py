"""Side views on the Playground: the controls' predicates, the data the strips are cut from, and the canvas that replaces the image's.

The Playground's image is a ``QLabel`` pixmap in a scroll area (zoom, pan, hover). With **Side views** ticked, that scroll area gives
way to one matplotlib canvas holding the same composed image (``PlaygroundState.base_rgb``: the live correction, the LUT, the tint,
every outline the tab draws), an XZ strip under it and a YZ strip beside it (``review.core.side_views_figure``, the figure Segmentation,
the Tracking film and Batch Export share). The cuts are made by ``review.domain.side_views`` from the field's whole stack, which is
read off the UI thread (``review.core.side_views_load.StackReader``) and kept for as long as the field is shown.

**What the strips are.** The Playground corrects *one plane* live (``correct_single_frame``); the strips are cut from the field's
whole stack (the member ``PlaygroundZ.ref``) with **that same correction laid over every plane**, on a worker, with the settings the
shown plane was corrected with (stage, flat-field mode, background method and their parameters, the reference fields the tab holds).
They are cut through the crosshair, in the tab's LUT and tint. Where the correction cannot be laid over every plane (its reference
field is still being built, or the planes could not be corrected) the strips are the raw planes and the figure says so
(:data:`RAW_STRIPS`, the shared sentence): a strip that looked corrected and was not would be a silent substitution.

**Correcting every plane is slow** (measured on an 11 x 2048² stack: about 1 s with Top-hat, 3 s with FOV median or an empty well,
10-13 s with Gaussian or Robust local mesh, 34-38 s with FFT band-pass or Sliding disk; :data:`CORRECTION_S_PER_MVOXEL`). So the
corrected stack is made through the shared reader, which runs one correction at a time and keeps only the newest setting waiting
behind it; the correction under way gives up between planes when a newer setting has been asked for (``StackReader.superseded``).
While it runs the strips say so, with the expected time when it is more than a few seconds (:func:`correcting_sentence`). Unticking
**Side views** drops both stacks (about 280 MB at that size: the raw planes and the corrected ones in float32).

**Outlines.** The strips carry none. The tab's *live* segmentation is of the one plane shown: it has no side view, and the corner says
so (:data:`LIVE_NO_VOLUME`) rather than drawing an outline in a strip that nothing computed. The pipeline's 3-D label volume would be
outlined in them, but the tab cannot show a whole-volume run's frame yet (``frame_load`` refuses it: "whole-volume Review is not built
yet"), so no field it shows has a label volume; when it can, ``review.data.volume_mask.label_stack`` is the reader to add here.

**A loose file** has no run, so its scale is whatever the file states. Its planes are read through the decode door (``frame_load.field_stack`` of a reference to its path) and its
Z step from the same file (``StackSource.z_step_um``, what ``write_stack`` records). It states no pixel size, so its strips print
``Pixel size and Z spacing unknown`` (or the pixel-size head the shared rule picks when the file records a Z step) and are never
drawn at a scale nobody stated, followed by the recorded step when there is one.

The crosshair is a click on the image; zoom narrows the shown region around it, and a drag on the image moves the region (pan), as
it moves the image without side views; the pointer's pixel value is shown over the image as it is without them. The Z bar's plane is
the plane line. Qt lives here and only here: the figure is pure matplotlib and the cuts are pure numpy.
"""

from __future__ import annotations

import logging
import weakref
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shiboken6
from PySide6.QtWidgets import QApplication, QLabel, QToolTip
from PySide6.QtGui import QCursor

from core.safe import swallow
from review.core.lazy import lazy
from review.core.side_views_load import StackReader, SUPERSEDED, weakly
from review.domain import side_views as sv
from widgets import form_registry
from widgets.canvas import make_canvas, scroll_host, set_hosted_visible

_logger = logging.getLogger("review")

# The tab's controller imports this module, so the controller's functions are reached through proxies (``review.core.lazy``): a
# call imports them on first use, and nothing here imports the controller at load time.
_CONTROLLER = "review.features.image_browser.playground.controller"
refresh_controls = lazy(_CONTROLLER, "refresh_controls")
playground_on_change = lazy(_CONTROLLER, "playground_on_change")
_resolve_lut = lazy(_CONTROLLER, "_resolve_lut")
_effective_correction_modes = lazy(_CONTROLLER, "_effective_correction_modes")
_needs_reference = lazy(_CONTROLLER, "_needs_reference")
_reference_fields_for = lazy(_CONTROLLER, "_reference_fields_for")
reference_token = lazy(_CONTROLLER, "reference_token")
pixel_text = lazy(_CONTROLLER, "pixel_text")

CANVAS_KEY = "_playground_side_canvas"
NOTE_KEY = "_playground_side_note"
#: The Z bar's registry key: ``zbar_view`` takes it from here (it imports this module, so this module cannot import it back).
BAR_KEY = "_playground_z_bar"

#: Said in the figure's corner when a correction is on and could not be laid over every plane (its reference field is still being
#: built, or the corrected stack could not be made): the shared sentence, so the strips never look corrected when they are not.
RAW_STRIPS = sv.RAW_STRIPS
#: Said in the corner when the tab's live segmentation is on: it is of one plane, so it has no side view.
LIVE_NO_VOLUME = "The live segmentation is one plane, so it has no side view."

TIP = ("Show the XZ and YZ views through a crosshair: an XZ strip under the image and a YZ strip beside it. "
       "Click the image to move the crosshair.")

#: Seconds a correction step takes per million voxels, measured with ``process_microscopy.correct_single_frame`` on 2048 x 2048
#: ``uint16`` planes (4.2 million voxels) in this repository's test container: Gaussian flat-field 0.94 s a plane, Top-hat 0.30,
#: Sliding disk 3.39, Robust local mesh 0.97, FFT band-pass 3.08, FOV median 0.07, empty-well background 0.12, an empty-well or
#: BaSiC flat-field division 0.01. A mode missing here is counted as free (it is a division or a subtraction of a held field).
CORRECTION_S_PER_MVOXEL = {"gaussian": 0.22, "top_hat": 0.072, "sliding_disk": 0.81, "robust_mesh": 0.23, "fft_bandpass": 0.73,
                           "fov_median": 0.017, "empty_well": 0.029}
#: Below this many expected seconds the sentence names no time (a figure rounded from a measurement on another machine is noise there).
SAY_SECONDS_ABOVE = 5.0


def correction_seconds(ff_mode: str, bg_method: str, voxels: int) -> float:
    """The expected time of correcting *voxels* voxels with these modes (:data:`CORRECTION_S_PER_MVOXEL`). The empty-well flat-field
    divides by a held field, so only a background ``empty_well`` costs its subtraction."""
    per = (CORRECTION_S_PER_MVOXEL.get(ff_mode, 0.0) if ff_mode != "empty_well" else 0.0) + CORRECTION_S_PER_MVOXEL.get(bg_method, 0.0)
    return per * voxels / 1e6


def correcting_sentence(ff_mode: str, bg_method: str, voxels: int) -> str:
    """What the strips (and the status line) say while the stack is being corrected: with the expected time when it is long."""
    seconds = correction_seconds(ff_mode, bg_method, voxels)
    if seconds < SAY_SECONDS_ABOVE:
        return "Correcting every plane of the stack for the side views…"
    return f"Correcting every plane of the stack for the side views (about {int(round(seconds / 5.0) * 5) or 5} s)…"


# ── what the controls offer ──────────────────────────────────────────────────────────────────────────────────────

def offered(ctx) -> bool:
    """Whether the shown frame is a stack the strips could be cut from (a dataset of 2-D images, or a frame with none, has none)."""
    z = ctx.state.playground.z_frame
    return z is not None and bool(z.stacks)


def unavailable_reason(ctx) -> str | None:
    """Why the **Side views** box is greyed (a field of one plane has nothing to cut), else ``None``."""
    # heavy: would load tifffile
    from review.core.z_bar_view import ONE_PLANE

    z = ctx.state.playground.z_frame
    return ONE_PLANE if z is not None and z.stacks and z.depth <= 1 else None


def active(ctx) -> bool:
    """Whether the strips are drawn now: the box is ticked, the frame is a stack and it holds more than one plane."""
    z = ctx.state.playground.z_frame
    return bool(ctx.state.playground.side_views and z is not None and z.stacks and z.depth > 1)


def reader(ctx):
    """The tab's one stack reader (made on first use: the state module holds it as an object, and imports nothing)."""
    st = ctx.state.playground
    if st.side_reader is None:
        st.side_reader = StackReader()
    return st.side_reader


def corr_reader(ctx):
    """The reader of the corrected stack (made on first use), kept apart from the raw one so a slider that changes the correction
    re-corrects the stack already held instead of reading the field again."""
    st = ctx.state.playground
    if st.side_corr_reader is None:
        st.side_corr_reader = StackReader()
    return st.side_corr_reader


def sync(ctx) -> None:
    """Re-read the dock's controls when what they offer changed (the frame turned into a stack, or out of one, or to one plane):
    the *Side views* boxes' ``visible`` and ``disabled`` are predicates of the shown frame, which is resolved after the dock was drawn.
    While the strips are not drawn (the box unticked, or a frame with no planes to cut) the stacks are not kept."""
    st = ctx.state.playground
    now = (offered(ctx), unavailable_reason(ctx), bool(st.side_views))
    if now != st.side_offer:
        st.side_offer = now
        refresh_controls(ctx)
    if not active(ctx):
        release(ctx)


def release(ctx) -> None:
    """Drop the raw and the corrected stacks (a read or correction under way lands into nothing)."""
    st = ctx.state.playground
    for r in (st.side_reader, st.side_corr_reader):
        if r is not None and (r.held or r.running is not None or r.queued is not None):
            r.clear()


# ── building ─────────────────────────────────────────────────────────────────────────────────────────────────────

def build(ctx, *, column_layout, scroll, parent, note_parent, note_layout) -> None:
    """Build the canvas (in *column_layout* just under *scroll*, the XY scroll area it replaces while on) and the phone's note (in
    *note_layout*, the dock's)."""
    from matplotlib.figure import Figure

    reg = ctx.widgets
    canvas = make_canvas(Figure(), parent)
    column_layout.insertWidget(column_layout.indexOf(scroll) + 1, scroll_host(canvas, parent), 1)
    reg.register(CANVAS_KEY, canvas)

    note = QLabel(sv.PHONE_NOTE, note_parent)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    note.hide()
    note_layout.addWidget(note)
    reg.register(NOTE_KEY, note)

    # The form registry keys its callables weakly on the note, so the callable may hold neither the note (its own key: the
    # entry would never be dropped) nor the context, which reaches the note through the widget registry; either kept the
    # closed shell alive for the process (tests/test_a_closed_shell_is_freed.py).
    note_ref, ctx_ref = weakref.ref(note), weakly(ctx)

    def phone_form(phone: bool) -> None:
        held, live = note_ref(), ctx_ref()
        if held is None or live is None or not shiboken6.isValid(held):
            return
        live.state.playground.side_phone = bool(phone)
        held.setVisible(bool(phone) and live.state.playground.side_views)
        if live.state.playground.side_views and active(live):
            with swallow("Side views: redrawing for the phone form failed", level=logging.WARNING):
                redraw(live)

    form_registry.register(note, phone_form, adapt_on_register=True)
    canvas.mpl_connect("button_press_event", lambda event: _on_press(ctx, event))
    canvas.mpl_connect("motion_notify_event", lambda event: _on_motion(ctx, event))
    canvas.mpl_connect("button_release_event", lambda event: _on_release(ctx, event))
    canvas.mpl_connect("scroll_event", lambda event: _on_scroll(ctx, event))
    canvas.mpl_connect("resize_event", lambda _event: redraw(ctx) if active(ctx) else None)


def is_shown(ctx) -> bool:
    """Whether the side-views canvas is on screen in the image's place."""
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    return canvas is not None and shiboken6.isValid(canvas) and canvas.isVisible()


def show(ctx, on: bool) -> None:
    """Show the canvas in place of the XY image's scroll area (*on*), or put the image back."""
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    if canvas is None or not shiboken6.isValid(canvas):
        return
    scroll = getattr(ctx.window, "_playground_image_canvas", None)
    set_hosted_visible(canvas, on)
    if scroll is not None and shiboken6.isValid(scroll):
        scroll.setVisible(not on)
    note = ctx.widgets.get_or_none(NOTE_KEY)
    if note is not None and shiboken6.isValid(note):
        note.setVisible(on and ctx.state.playground.side_phone)


# ── the data ─────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Field:
    """What the strips are cut from: a dataset member (``ref``) or a loose file (``path``)."""

    well: str | None
    fov: str | None
    tp: str | None
    ref: object
    path: str | None
    depth: int


def _field(ctx) -> _Field | None:
    st = ctx.state.playground
    z = st.z_frame
    loose = str(st.loose_image_path or "").strip()
    if loose:
        return _Field(None, None, None, None, loose, z.depth)
    if z.ref is None:
        return None
    return _Field(st.well, st.fov, st.timepoint, z.ref, None, z.depth)


def _key(f: _Field) -> tuple:
    """Everything that makes the stack read different: the member and its stamp, and the field (a loose file: its path and stamp)."""
    # heavy: would load pandas, tifffile
    from review.data.image_discovery import source_stamp

    if f.path is not None:
        try:
            stat = Path(f.path).stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = (0, 0)
        return ("loose", f.path, stamp, f.depth)
    return (getattr(f.ref, "full_path_str", id(f.ref)), source_stamp(f.ref), f.well, f.fov, f.tp)


def _assemble(f: _Field) -> tuple | None:
    """Worker thread: ``(stack, z_step_um)``: every plane through the decode door (``frame_load.field_stack``; a loose file is a
    reference to its path, with the Z step the file records, read from its metadata alone, else ``None``). ``None`` when the planes
    do not decode."""
    # heavy: would load tifffile
    from review.data.frame_load import field_stack

    if f.path is not None:
        # heavy: would load tifffile
        from pipeline.zstack import open_stack
        # heavy: would load pandas, tifffile
        from review.data.image_discovery import ImgRef

        stack = field_stack(ImgRef(disk_path=Path(f.path)))
        if stack is None or stack.ndim != 3:
            return None
        with open_stack(Path(f.path)) as st:                    # the metadata only: no plane is decoded here
            step = st.z_step_um
        return stack, step
    stack = field_stack(f.ref)
    if stack is None:
        return None
    return stack, None


def _data(ctx, f: _Field) -> tuple | str:
    """``(stack, z_step_um)`` when read; else the sentence saying why not (reading, or could not be)."""
    return reader(ctx).get(_key(f), lambda: _assemble(f), lambda: _landed(ctx))


def _landed(ctx) -> None:
    """A read ended: draw again through the tab's own redraw (which also says it on the status line)."""
    if active(ctx):
        playground_on_change(ctx)


# ── drawing ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _plane(ctx, depth: int) -> int | None:
    """The page of the stack the plane line marks: the plane the Z bar chose, else the plane the run measured this field on (none
    under a projection, which is no one plane)."""
    z = ctx.state.playground.z_frame
    index = z.view.plane_index if z.view.kind == "plane" else (z.measured_index if z.view.kind == "measured" else None)
    return None if index is None else max(0, min(depth - 1, int(index)))


def _correction(ctx, loose: bool) -> tuple | None:
    """``(ff_mode, bg_method, ff, bg)``: the correction the XY image shows, as the tab's own seams resolve it (the stage, the modes a
    loose file drops, the reference fields downgraded where they could not be built) — ``None`` when it needs a reference field that
    is still being built (the tab builds it and redraws, which asks again)."""
    st = ctx.state.playground
    if st.source == "raw":
        return "none", "none", None, None
    ff_mode, bg_method, _refusal = _effective_correction_modes(ctx, loose=loose)
    if loose or not _needs_reference(ff_mode, bg_method):
        return ff_mode, bg_method, None, None
    if not st.background_well:
        return "none", "none", None, None
    ref = _reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method, chan=(st.channel or "").lower())
    if ref.pending:
        return None
    return ref.ff_mode, ref.bg_method, ref.ff, ref.bg


def _correct_stack(stack: np.ndarray, settings: tuple, superseded=lambda: False):
    """Worker thread: ``(corrected,)``, *stack* with ``process_microscopy.correct_single_frame`` applied to every plane, with the
    settings the live frame was corrected with — what the XY image is for the one plane shown, for each plane of the strips. Between
    planes it asks *superseded* and gives up (``SUPERSEDED``) once a newer setting is wanted."""
    # heavy: would load matplotlib, matplotlib.backends, scipy
    import process_microscopy as pm

    ff_mode, bg_method, radius, fft_small, mesh_ratio, mesh_sigma, ff, bg = settings
    out = np.empty(stack.shape, np.float32)
    for k in range(stack.shape[0]):
        if superseded():
            return SUPERSEDED
        out[k] = pm.correct_single_frame(stack[k], flatfield_mode=ff_mode, background_method=bg_method, radius=radius,
                                         fft_small=fft_small, mesh_ratio=mesh_ratio, mesh_sigma=mesh_sigma, ff_field=ff, bg_field=bg)
    return (out,)


def _corrected(ctx, f: _Field, stack: np.ndarray, loose: bool) -> tuple:
    """``(stack, raw_note)``: *stack* with the tab's correction on every plane, or the raw stack with the shared note where it could
    not be (the reference field is still being built, or the planes could not be corrected). While the correction runs:
    ``(sentence, False)``, the sentence :func:`correcting_sentence` gives."""
    st = ctx.state.playground
    modes = _correction(ctx, loose)
    if modes is None:
        return stack, True
    ff_mode, bg_method, ff, bg = modes
    if ff_mode in ("", "none") and bg_method in ("", "none"):
        return stack, False
    settings = (ff_mode, bg_method, st.radius, st.fft_small, st.mesh_ratio, st.mesh_sigma, ff, bg)
    # Keyed on every setting the correction reads, and on the reference fields' cache keys and the count of fields filed
    # (``reference_token``), so a field rebuilt under the same key re-corrects the planes.
    key = (_key(f), ff_mode, bg_method, st.radius, st.fft_small, st.mesh_ratio, st.mesh_sigma, reference_token(st, ff_mode, bg_method))
    corr = corr_reader(ctx)
    got = corr.get(key, lambda: _correct_stack(stack, settings, lambda: corr.superseded(key)), lambda: _landed(ctx))
    if got == sv.READING:
        return correcting_sentence(ff_mode, bg_method, int(stack.size)), False
    if isinstance(got, str):
        return stack, True
    return got[0], False


def _inputs(ctx) -> tuple | None:
    """``(SideInputs, Region)`` for the shown frame, or ``None`` when the image is not drawn."""
    # heavy: would load matplotlib, matplotlib.backends
    from review.core.side_views_figure import SideInputs
    # heavy: would load tifffile
    from review.data.dataset_dims import dataset_scale, source_planes
    st = ctx.state.playground
    rgb = st.base_rgb
    if rgb is None:
        return None
    h, w = rgb.shape[:2]
    z = st.z_frame
    f = _field(ctx)
    loose = f is not None and f.path is not None
    message = "" if loose else sv.uneven_planes(source_planes(ctx)[0])
    data = _data(ctx, f) if f is not None and not message else None
    if isinstance(data, str):
        message, data = data, None
    stack = data[0] if data is not None else None
    loose_step = data[1] if data is not None and loose else None
    if stack is not None and stack.shape[1:] != (h, w):
        stack, message = None, sv.MISMATCH
    raw_note = False
    if stack is not None:
        stack, raw_note = _corrected(ctx, f, stack, loose)
        if isinstance(stack, str):
            stack, message = None, stack
    x, y = sv.clamp_point(st.side_x if st.side_x is not None else w // 2, st.side_y if st.side_y is not None else h // 2, w, h)
    region = sv.visible_region(w, h, st.zoom, st.side_centre if st.side_centre is not None else (x, y))
    um_px, um_plane = (None, loose_step) if loose else dataset_scale(ctx)
    cuts = sv.side_cuts(stack, x, y, region, st.side_mode) if stack is not None else None
    depth = stack.shape[0] if stack is not None else 1
    arr = st.display_arr
    notes = []
    if cuts is not None:
        if raw_note:
            notes.append(RAW_STRIPS)
        if st.seg_live:
            notes.append(LIVE_NO_VOLUME)
    inp = SideInputs(rgb=rgb, cuts=cuts, depth=depth, plane=_plane(ctx, depth) if cuts is not None else None,
                     plane_numbers=z.numbers, aspect=sv.plane_aspect(um_px, um_plane), um_per_plane=um_plane, um_per_px=um_px,
                     lut=_resolve_lut(ctx, arr) if arr is not None else (0.0, 1.0), tint=tuple(st.tint_color),
                     included=None, focused=None, phone=st.side_phone, note="\n".join(notes), message=message)
    return inp, region


def sentence(ctx) -> str:
    """The first sentence of the status line while side views are drawn (the cuts' own, or the reason there are none); ``""`` when they are off."""
    st = ctx.state.playground
    return st.side_sentence if active(ctx) else ""


def redraw(ctx) -> dict | None:
    """Draw the side-views figure from the tab's current image and state. Returns what the figure drew
    (``review.core.side_views_figure.draw_side_views``), ``None`` when side views are off or there is nothing to draw."""
    # heavy: would load matplotlib, matplotlib.backends
    from review.core.side_views_canvas import hold_readable
    from review.core.side_views_figure import draw_side_views

    st = ctx.state.playground
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    if not active(ctx) or canvas is None or not shiboken6.isValid(canvas):
        return None
    st.side_sentence = ""
    made = _inputs(ctx)
    if made is None:
        return None
    inp, region = made
    hold_readable(canvas, inp, region)
    drawn = draw_side_views(canvas.figure, inp, region)
    canvas.draw_idle()
    canvas._side_drawn = drawn
    canvas._side_inputs = inp
    st.side_sentence = inp.message if inp.cuts is None else sv.status_line(inp.cuts)
    return drawn


# ── the pointer ──────────────────────────────────────────────────────────────────────────────────────────────────

def _drag_distance() -> int:
    """How far the pointer may move between press and release for the press to be a click (which moves the crosshair) rather than a
    drag (which moves the shown region): the platform's own drag threshold, ``QApplication.startDragDistance``."""
    return int(QApplication.startDragDistance())


def _drag(ctx):
    return ctx.runtime.playground.side_drag


def _on_press(ctx, event) -> None:
    """A press on the XY axes starts what is either a click (the crosshair) or a drag (the region), decided on release."""
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    drawn = getattr(canvas, "_side_drawn", None)
    st = ctx.state.playground
    if drawn is None or event.inaxes is not drawn["xy"] or event.xdata is None or st.base_rgb is None or event.button != 1:
        ctx.runtime.playground.side_drag = None
        return
    region = drawn["layout"]
    h, w = st.base_rgb.shape[:2]
    centre = st.side_centre
    if centre is None:
        centre = (st.side_x if st.side_x is not None else w // 2, st.side_y if st.side_y is not None else h // 2)
    centre = sv.clamp_centre(w, h, st.zoom, centre)                 # a centre kept from another zoom, held where it shows
    ctx.runtime.playground.side_drag = {"x": event.x, "y": event.y, "centre": tuple(centre), "scale": region["scale"], "moved": False,
                                        "data": (event.xdata, event.ydata)}


def _on_motion(ctx, event) -> None:
    """A drag moves the shown region with the pointer; a hover over the image shows that pixel's value, as over the image alone."""
    drag = _drag(ctx)
    st = ctx.state.playground
    if drag is not None and event.x is not None:
        dx, dy = event.x - drag["x"], event.y - drag["y"]
        slop = _drag_distance()
        if drag["moved"] or abs(dx) > slop or abs(dy) > slop:
            drag["moved"] = True
            scale = max(drag["scale"], 1e-6)
            cx, cy = drag["centre"]
            h, w = st.base_rgb.shape[:2] if st.base_rgb is not None else (0, 0)
            centre = (cx - dx / scale, cy + dy / scale)              # matplotlib's y grows upwards, the image's downwards
            st.side_centre = sv.clamp_centre(w, h, st.zoom, centre) if w and h else centre
            redraw(ctx)
        return
    canvas = ctx.widgets.get_or_none(CANVAS_KEY)
    drawn = getattr(canvas, "_side_drawn", None)
    if drawn is None or event.inaxes is not drawn["xy"] or event.xdata is None or st.display_arr is None:
        return
    text = pixel_text(st.display_arr, int(event.xdata + 0.5), int(event.ydata + 0.5))
    if text is not None:
        QToolTip.showText(QCursor.pos(), text)
        canvas._side_hover = text


def _on_release(ctx, event) -> None:
    """A press that did not move is a click on the image: the crosshair goes there. A drag has already moved the region."""
    drag = _drag(ctx)
    ctx.runtime.playground.side_drag = None
    st = ctx.state.playground
    if drag is None or drag["moved"] or st.base_rgb is None:
        return
    x, y = drag["data"]
    h, w = st.base_rgb.shape[:2]
    st.side_x, st.side_y = sv.clamp_point(x + 0.5, y + 0.5, w, h)
    st.side_centre = None                                          # the region follows the crosshair again
    playground_on_change(ctx)


def _on_scroll(ctx, event) -> None:
    """Shift + wheel steps the plane (as over the image); the plain wheel zooms."""
    # heavy: would load tifffile
    from review.core.z_bar_view import scrub_from_scroll, shift_held
    if event.button not in ("up", "down"):
        return
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if shift_held(event):
        if bar is not None:
            scrub_from_scroll(bar, event)
        return
    st = ctx.state.playground
    st.zoom = max(0.1, min(8.0, st.zoom * (1.25 if event.button == "up" else 1 / 1.25)))
    playground_on_change(ctx)
