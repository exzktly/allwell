"""Segmentation's clicked cell on the inspector's Detail tab, and what that tab says while nothing is picked there.

On a whole-volume run the page's clicked cell opens in the Cell Inspector (a right-click, ``_navigate.inspect_on_right_click``).
On any other run a click shows it in the one-cell viewer (``review.core.cell_viewer_view``), an instance of the page's own:
a widget on the Detail tab belongs to one page, so sharing Scatter Plot's would take its pick away, and each page's late load
lands in its own.

The label keeps the frame its label image was drawn for (``_mask_field``, set by the renderer). A refresh that cannot draw
leaves the last picture up while the menus already name another frame, and a cell is read from the menus, so nothing is
offered or kept there until the two agree.
"""

from __future__ import annotations

from review.core import inspector_service
from review.core.cell_focus import focused_nucleus_in
from review.core.cell_viewer_view import CellAddress, CellViewer
from review.data.volume_mask import is_volume
from review.features.image_browser.review_image._detail_phone import follow, on_phone

LEAF = "Segmentation"
NO_CELL_CLICK = "No cell selected. Click a cell to see it here."
NO_CELL_RIGHT_CLICK = "No cell selected. Right-click a cell to see it here."
CSV_BUTTON = "Show in Review CSV"
CSV_TIP = "Open Review CSV on this cell's row"
AUTO_TIP = "For the channel on the page: fit its brightness to the picture there, as the page's Auto does"


def shown_field(ctx) -> tuple | None:
    """``(well, fov_raw, tp_raw)`` of the frame on the canvas, read from the pickers without driving them, or ``None``."""
    well = ctx.state.preview.selected_well
    fov_menu = ctx.widgets.get_or_none("_review_image_fov_menu")
    tp_menu = ctx.widgets.get_or_none("_review_image_tp_menu")
    if well is None or fov_menu is None or tp_menu is None:
        return None
    fov_raw, tp_raw = str(fov_menu.currentText() or "").strip(), str(tp_menu.currentText() or "").strip()
    return (well, fov_raw, tp_raw) if fov_raw and tp_raw else None


def _mask_on_show(ctx) -> object | None:
    """The label image a click on the picture reads, when the picture is of the frame the menus name; else ``None``."""
    label = ctx.runtime.review_image.label
    field = shown_field(ctx)
    if label is None or field is None or getattr(label, "_mask_field", None) != field:
        return None
    return getattr(label, "_mask_arr", None)


def a_click_finds_a_cell(ctx) -> bool:
    """Whether a click on the picture as it stands would fill Detail: not while it edits or crops, not while the side views
    stand in for the image, and only over a segmentation with a cell in it."""
    ri = ctx.state.review_image
    if ri.include_edit_mode or ri.crop_edit_mode or ri.side_views:
        return False
    if is_volume(ctx) and (on_phone() or not ctx.features.query("cell_inspector.can_inspect", ctx, default=False)):
        return False                     # a whole volume's way in is a right-click, which a phone has no ordinary way to make
    mask = _mask_on_show(ctx)
    return mask is not None and bool(mask.any())


def _hint_text(ctx) -> str:
    return NO_CELL_RIGHT_CLICK if is_volume(ctx) else NO_CELL_CLICK


def declare_hint(ctx=None, owner=None) -> None:
    """Declare the empty tab's words; with the page's widget, ask again when phone layout turns on or off."""
    inspector_service.set_detail_hint(LEAF, _hint_text, when=a_click_finds_a_cell)
    if owner is not None:
        follow(owner, lambda _on: sync(ctx))


def sync(ctx) -> None:
    """The page drew again, or changed what a click does: the viewer takes its channel, Stage, brightness and mask, and the
    empty tab's words are asked again."""
    viewer = getattr(ctx.runtime.review_image, "cell_viewer", None)      # none until a first click
    if viewer is not None:
        if viewer.match_page(*_page_image(ctx)):
            viewer.reload()
        else:
            viewer.page_refreshed()
    inspector_service.sync_hint(ctx)


def _is_current(viewer: CellViewer) -> bool:
    """Whether the cell on show is the one the page rings: the focused cell, in the frame on screen."""
    ctx, a = viewer.ctx, viewer.address
    mask = _mask_on_show(ctx)
    return (a is not None and mask is not None and (a.well, a.fov, a.tp) == shown_field(ctx)
            and focused_nucleus_in(ctx, a.well, a.fov, a.tp) == a.nucleus_id and bool((mask == a.nucleus_id).any()))


def _page_image(ctx) -> tuple[str, str]:
    return str(ctx.state.channel.active_image_channel or ""), ctx.state.review_image.image_source


def _viewer(ctx, to_csv, page_auto, logger) -> CellViewer:
    viewer = ctx.runtime.review_image.cell_viewer
    if viewer is not None:
        return viewer

    def redraw() -> None:
        # The window is the channel's shared one, which the picture beside the viewer is drawn with.
        ctx.state.review_image.preserve_view_on_refresh = True
        ctx.features.query("review_image.refresh", ctx)

    def show_row(shown: CellViewer) -> None:
        a = shown.address
        if a is not None:
            to_csv(ctx, a.fov, a.tp, str(a.nucleus_id), logger)

    def auto(channel: str) -> bool:
        if channel.lower() != _page_image(ctx)[0].lower():
            return False        # the page's Auto fits its own picture: another channel's window is simply forgotten
        page_auto(ctx)
        return True

    actions = [(CSV_BUTTON, CSV_TIP, show_row)] if ctx.features.get("Review CSV") is not None else []
    viewer = CellViewer(ctx.window, ctx, is_current=_is_current, offer_segmentation=False,
                        on_window_changed=redraw, actions=actions, on_auto=auto, auto_tip=AUTO_TIP)
    viewer.hide()
    if actions:          # Review CSV is not a page a phone is offered

        def offer(phone: bool) -> None:
            viewer.set_action_offered(CSV_BUTTON, not phone)

        follow(viewer, offer)
        offer(on_phone())
    ctx.runtime.review_image.cell_viewer = viewer
    return viewer


def show_clicked(ctx, nucleus_id: int, to_csv, page_auto, logger) -> bool:
    """Show the clicked nucleus on Detail. ``False`` when this viewer is not the page's (a whole volume, or a picture that is
    not of the frame the menus name); *to_csv* opens the cell's Review CSV row, from the viewer's button, and *page_auto* is
    the page's own *Auto*."""
    if is_volume(ctx) or _mask_on_show(ctx) is None:
        return False
    viewer = _viewer(ctx, to_csv, page_auto, logger)
    viewer.match_page(*_page_image(ctx), always=True)
    well, fov, tp = shown_field(ctx)
    viewer.show_cell(CellAddress(well, fov, tp, int(nucleus_id)))
    inspector_service.show_detail(ctx, viewer, viewer.title, anchor=ctx.runtime.review_image.label)
    return True


def clicked_nothing(ctx) -> None:
    """A click that found no cell empties Detail of the last one. A click in Edit mode is an edit, and leaves it."""
    viewer = ctx.runtime.review_image.cell_viewer
    if viewer is not None and not ctx.state.review_image.include_edit_mode:
        inspector_service.forget_detail(ctx, viewer)
