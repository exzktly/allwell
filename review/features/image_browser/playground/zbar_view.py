"""The Playground's Z bar: which plane of a Z-stack the tab works on, against the frame the run measured.

The tab corrects a frame live (``Correct up to``) and segments it live (``Segment``), so unlike Segmentation it has no reason to
keep a plane or a projection the run did not measure out of those: the user's ruling (the tracker's §8a, Q52) is that **the
live correction and the live segmentation run on the shown frame, and the status says so** (``Tuning on plane 6 of 11; the run
measured on max projection.``), so a user does not carry parameters tuned on one plane into a run that measured another
without knowing. The pipeline mask the live segmentation is compared against belongs to the measured frame, so under any other
view its outlines are drawn dashed (the Segmentation page's own rule, ``review_image.renderer.look_only_dash_mask``).

The bar is the app's (:class:`review.core.z_bar_view.ZBar`, the one view the single-frame viewers share); this module builds it
under the canvas, resolves what a frame rests on along Z (:class:`PlaygroundZ`, kept on ``PlaygroundState.z_frame`` by
``controller._resolve_frame``), and puts the bar, the chip and the *Show* choice of a phone's controls in the state that frame
allows.

A **loose file has no run**: nothing can be "as measured" for it, so it opens as its max projection (the pipeline's default
for a stack), the *As measured* entry of *Show* is disabled with :data:`LOOSE_REASON`, and the chip says
``Max of 11 planes · loose file, not measured``.
"""

from __future__ import annotations

import weakref
from dataclasses import dataclass

import numpy as np
import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QWidget

from review.core.z_bar_view import NEEDS_IN_FOLDER, ZBar, add_phone_show, build_bar, sync_phone_show, update_chip
from review.domain.z_view import (
    ZRead, ZView, is_look_only, loose_chip_text, loose_tuning_text, tuning_text,
)
from review.features.image_browser.review_image.renderer import look_only_dash_mask
from review.features.image_browser.review_image.worker import request_decode
from pipeline.zstack_record import handling_phrase
from ui import theme

BAR_KEY = "_playground_z_bar"
CHIP_KEY = "_playground_z_chip"
PHONE_SHOW_KEY = "_playground_phone_show"

LOOSE_REASON = f"A loose file has no run; it opens as its {handling_phrase('max')}."


@dataclass(frozen=True)
class PlaygroundZ:
    """What the frame shown rests on along Z, for one refresh."""

    #: Whether the frame is a stack the bar steps through; ``False`` hides the bar and the chip (a 2-D dataset or file).
    stacks: bool
    #: The planes of the shown member (``0``: none was found).
    depth: int
    #: The shared view the user chose.
    view: ZView
    #: What the decode asked for: ``None`` is page 0 (a 2-D frame) or a best-focus field with no recorded plane.
    read: ZRead | None
    #: The plane a ``plane`` or ``best_focus`` run measured this field on (0-based); ``None`` for a projection run or a file.
    measured_index: int | None = None
    record: dict | None = None
    phase: bool = False
    well: str | None = None
    numbers: tuple[int, ...] | None = None
    total: int | None = None
    #: A loose file, which has no run.
    loose: bool = False
    #: The shown member's reference (``None`` for a loose file or when none was found), for the step's decode.
    ref: object = None


def shared_view(ctx) -> ZView:
    """The Z view the user chose (``ctx.state.image_view``); *As measured* where the state holds none (a bare test ctx)."""
    image_view = getattr(ctx.state, "image_view", None)
    return image_view.z_view if image_view is not None else ZView.MEASURED


# ── what a frame rests on ────────────────────────────────────────────────────────────────────────────────────────────

def loose_read(view: ZView, depth: int) -> ZRead | None:
    """The read of a loose file under *view*: ``None`` for a single image, else the plane or projection named, and the max
    projection for *As measured* (a loose file has no run, so the pipeline's default for a stack stands in for it)."""
    if depth <= 1:
        return None
    if view.kind == "measured":
        return ZRead("max")
    if view.kind == "plane":
        return ZRead("plane", view.plane_index)
    return ZRead(view.kind)


def loose_z(view: ZView, depth: int) -> PlaygroundZ:
    return PlaygroundZ(stacks=depth > 1, depth=depth, view=view, read=loose_read(view, depth), loose=True)


def dataset_z(ctx, cache: dict, well: str, chan_upper: str, tp, fov) -> PlaygroundZ:
    """Resolve the Z handling of a dataset frame: the read the decode door is given for the shared view, the depth the bar steps
    through, the plane the run measured, and the numbering of a cut file.

    A dataset of 2-D images gives ``stacks=False`` (``dataset_dims.dataset_offers_z_bar``, the per-dataset rule the three
    single-frame viewers share), so it reads and draws as it always did; a dataset of stacks gives ``stacks=True`` whatever the
    shown field's depth is, and the bar is greyed for a one-plane field or a missing member. Raises ``ValueError`` /
    ``NotImplementedError`` for a ``z`` block the decode door refuses (``review.domain.z_view.resolve``)."""
    from review.data import frame_load
    from review.data.dataset_dims import dataset_offers_z_bar
    from review.data.image_repository import ImageRepository
    from review.data.nanowell_images import is_nanowell_frame

    view = shared_view(ctx)
    if is_nanowell_frame(chan_upper) or frame_load.is_nuc_seg(chan_upper):
        return PlaygroundZ(False, 0, view, None, well=well)
    chan_lower = frame_load.base_channel(chan_upper).strip().lower()
    # The shown planes are the raw member's: the Playground corrects live from raw, whatever the stage.
    fluor = frame_load.load_well_channel(ctx, cache, well, chan_lower, use_tophat=False)
    ref, _kind = frame_load.match_image_ref(fluor, fov, tp) if fluor else (None, "")
    depth = ImageRepository.page_count(ref) if ref is not None else 0
    read = frame_load.read_for_field(ctx, view, well, chan_lower, tp, fov)
    read = None if read is False else read           # a best-focus field with no record: the frame's own note says so
    frame = frame_load.resolve_frame(ctx, well=well, fov=fov, tp=tp, chan_lower=chan_lower, depth=depth)
    return PlaygroundZ(stacks=dataset_offers_z_bar(ctx), depth=depth, view=view, read=read,
                       measured_index=frame.measured_index, record=frame.record, phase=frame.phase, well=well,
                       numbers=frame.numbers, total=frame.total, ref=ref)


def tuning_line(ctx) -> str:
    """The status line saying the tab works on a plane or projection the run did not measure; ``""`` under *As measured*."""
    z = ctx.state.playground.z_frame
    if z is None or not z.stacks or not is_look_only(z.view):
        return ""
    if z.loose:
        return loose_tuning_text(z.view, z.depth)
    info = getattr(ctx.state.dataset, "pipeline_info", None) or {}
    return tuning_text(z.view, z_block=info.get("z"), field_record=z.record, well=z.well, numbers=z.numbers,
                       source_total=z.total, depth=z.depth)


# ── the outlines of a frame the run did not measure ──────────────────────────────────────────────────────────────────

def paint_dashed_outline(rgb: np.ndarray, mask, color=(255, 255, 255)) -> np.ndarray:
    """Paint *mask*'s label boundaries into *rgb* dashed, in place: the pipeline's outlines on a frame it did not measure."""
    from review.core.frame_render import boundary_mask

    boundary = boundary_mask(mask, rgb.shape[:2])
    if boundary is not None:
        rgb[boundary & look_only_dash_mask(*boundary.shape)] = np.asarray(color, dtype=np.uint8)
    return rgb


# ── the widgets ──────────────────────────────────────────────────────────────────────────────────────────────────────

class DockScopes:
    """The dock as the *band* :func:`review.core.z_bar_view.add_phone_show` asks for: the Playground has no control band, its
    controls are the dock, so the phone's *Show* choice is a labelled row there, in the Frame section."""

    def __init__(self, row_factory) -> None:
        self._row = row_factory

    def add_scope(self, label: str, widget: QWidget) -> QWidget:
        cell = self._row(label)
        cell.layout().addWidget(widget)
        return cell.parentWidget()


def create_bar(ctx, column: QWidget) -> ZBar:
    """The bar, built before the dock so the dock's phone-only *Show* row can drive it: hidden until the dataset holds
    stacks, with ``,`` and ``.`` stepping it while the keyboard focus is in *column* (the canvas and the bar)."""
    return build_bar(ctx, BAR_KEY, column, margins=(0, theme.Spacing.xs, 0, 0))


def add_dock_show(ctx, bar: ZBar, row_factory) -> None:
    """*Show* in a phone's controls (the bar has no room for it there); hidden at the desk, where the bar holds it."""
    add_phone_show(ctx, DockScopes(row_factory), bar, key=PHONE_SHOW_KEY)


def attach(ctx, bar: ZBar, layout, canvas, label) -> None:
    """Put *bar* in *layout* under the canvas, the chip over the canvas's corner, and Shift + wheel over the image on the bar."""
    from widgets.status_chip import StatusChip

    layout.addWidget(bar)
    chip = ctx.widgets.register(CHIP_KEY, StatusChip("", canvas.viewport()))
    chip.setAttribute(Qt.WA_TransparentForMouseEvents)
    chip.hide()

    def _wheel(event) -> None:
        # Shift + wheel scrubs; the plain wheel is the canvas's (the scroll area under the label) as it always was.
        if not bar.scrub_from_wheel(event):
            event.ignore()

    label.wheelEvent = _wheel


def place_chip(ctx) -> None:
    """The chip sits over the image's top-left corner, above the image and out of the mouse's way."""
    chip = ctx.widgets.get_or_none(CHIP_KEY)
    if chip is not None and shiboken6.isValid(chip):
        chip.adjustSize()
        chip.move(theme.Spacing.sm, theme.Spacing.sm)
        chip.raise_()


def z_view_listener(ctx, label: QWidget, redraw):
    """The shared Z view changed (a step on this bar, or another viewer's): redraw when the page is on screen. A page that is
    not shown redraws when it is next opened. Holds the page's label weakly.

    A dataset frame's plane is decoded off the UI thread first (``review_image.worker.request_decode``, the Segmentation page's
    own path, with this tab's state as its holder), so a step on a large stack does not stall the bar; *redraw* runs when the
    plane has landed, and a plane no longer the newest request is not drawn. A loose file, a projection that cannot be told, or
    a view the door refuses is redrawn at once (the redraw says why)."""
    ref = weakref.ref(label)

    def _changed(_view) -> None:
        shown = ref()
        if shown is None or not shiboken6.isValid(shown) or not shown.isVisible():
            return
        request = _decode_request(ctx)
        if request is None:
            redraw(ctx)
            return
        member, read, depth = request
        request_decode(ctx, member, read, depth, redraw=redraw, holder=ctx.state.playground, bar_key=BAR_KEY)

    return _changed


def _decode_request(ctx) -> tuple | None:
    """``(member, read, depth)`` to decode for the shown dataset frame under the shared view, or ``None`` when the redraw can
    go ahead at once (a loose file, a 2-D frame, no frame addressed, a view the door refuses)."""
    st = ctx.state.playground
    if str(st.loose_image_path or "").strip() or not (st.well and st.channel and st.timepoint and st.fov):
        return None
    try:
        z = dataset_z(ctx, st.image_cache, st.well, st.channel, st.timepoint, st.fov)
    except (ValueError, NotImplementedError):
        return None
    if z.ref is None or z.read is None or z.depth <= 1:
        return None
    return z.ref, z.read, z.depth


def sync_z(ctx) -> None:
    """Put the bar, the chip and the phone's *Show* in the state the shown frame allows (``PlaygroundState.z_frame``)."""
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if bar is None or not shiboken6.isValid(bar):
        return
    z = ctx.state.playground.z_frame
    stacks = z is not None and z.stacks
    if stacks:
        bar.sync(stacks=True, depth=z.depth, measured_index=z.measured_index, numbers=z.numbers, total=z.total,
                 no_input_reason=NEEDS_IN_FOLDER)
    else:
        bar.setVisible(False)
    _sync_chip(ctx, z if stacks else None)
    phone = ctx.widgets.get_or_none(PHONE_SHOW_KEY)
    _sync_measured_entry(bar, phone, loose=bool(stacks and z.loose))
    sync_phone_show(phone, bar)


def _sync_chip(ctx, z: PlaygroundZ | None) -> None:
    chip = ctx.widgets.get_or_none(CHIP_KEY)
    if chip is None or not shiboken6.isValid(chip):
        return
    if z is None:
        chip.hide()
    elif z.loose:
        chip.setText(loose_chip_text(z.view, z.depth))
        chip.show()
    else:
        update_chip(chip, ctx, z, well=z.well)
    place_chip(ctx)


def _sync_measured_entry(bar, phone_item, *, loose: bool) -> None:
    """A loose file has no run, so *As measured* is not a choice of *Show*: its entry is disabled, with the reason, in the bar's
    combo and in the phone's. Enabled again for a frame of a dataset."""
    combos = [bar.show_combo]
    if phone_item is not None and shiboken6.isValid(phone_item):
        combos += phone_item.findChildren(QComboBox)
    # Greyed through the combo's own item data (the flags a QStandardItemModel keeps at ``UserRole - 1``), never through a
    # ``model().item()`` wrapper (``ui/controls/build.py``'s choice adapter says why).
    on = int((Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled).value)
    off = int(Qt.ItemFlag.ItemIsSelectable.value)
    for combo in combos:
        if combo.count() == 0:
            continue
        combo.setItemData(0, off if loose else on, Qt.UserRole - 1)
        combo.setItemData(0, LOOSE_REASON if loose else "", Qt.ToolTipRole)
