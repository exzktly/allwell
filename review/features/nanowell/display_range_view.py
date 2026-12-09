"""The Nanowells page's **Display range**: the brightness window its pictures of the image channel are drawn with.

Asked for: a display range for the nanowell channels "just like the other places in the app" — the *min* / *max*
window with an **Auto** that Review Image, the Image Table and the Cell Browser give a channel — and, once set
anywhere on the page, kept that way for every render until it is changed again.

So it is the page's own setting (``NanowellState.display_ranges``, one range per image channel, kept with the page's
settings), not the per-channel store the other viewers share: Review Image writes its automatic window into that
store whenever it draws, which would change the page's range without anyone touching it.

One setting, offered in one place: the **Display range** row of the page's Appearance tab (a page-row spec,
``_section_controls.DISPLAY_SPECS``), reading the range in force and opening the *min* / *max* / **Auto** page. It was a button beside each place the image channel is offered — the
crop strip, the pop-out, the Extremes view and the Array view's Image — four buttons for one value, which crowded the
band (the surfaces work, #1374 and after); every picture still follows it. Blank fields are Auto: each picture takes its
own percentile scale, as it did before there was a control.
"""

from __future__ import annotations

from review.features.nanowell import controller as nwc
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

#: The row's title, and its page's.
RANGE_TITLE = "Display range"

RANGE_TIP = ("The brightness window the crops, the pop-out, the Extremes montage and the Array view's full-resolution "
        "image of this channel are drawn with, in the image's own units, kept until you change it. Blank is Auto: "
        "each picture is stretched from the 1st to the 99th percentile of its pixels.")


def _number(text: str) -> float | None:
    try:
        return float(str(text).strip())
    except ValueError:
        return None


def _fmt(value) -> str:
    return "" if value is None else f"{value:g}"


def summary(ctx) -> str:
    """What the Display range row says after its title: the range in force for the page's image channel, or Auto."""
    chosen = nwc.display_range(ctx)
    return "auto" if chosen is None else f"{_fmt(chosen[0])}–{_fmt(chosen[1])}"


#: Registry key of the page's one range page (``widgets.range_page.RangePage``).
RANGE_PAGE = "_nw_range_page"


#: The range as a spec: ``(low, high)`` (``(None, None)`` for Auto), kept on the page's binder while the range page is open.
DISPLAY_RANGE = ControlSpec(
    id="display_range_value", kind=k.RANGE, label="Display range", place=k.appearance("Pictures"),
    bind="nanowell.display_range", label_hidden="the range page carries the caption and the two fields")


def read_range(ctx) -> tuple:
    chosen = nwc.display_range(ctx)
    return (None, None) if chosen is None else (chosen[0], chosen[1])


def open_display_range(ctx, anchor) -> None:
    """Show the Display range page in the inspector, seeded from the range in force. *min* and *max* apply when
    either is edited and both are numbers, the high above the low; **Auto** clears them and gives the pictures back
    their own scale; **Reset** returns to the range the page opened with. Pressing the button again leaves the page.
    The page is built for each opening (a ``RangePage`` adopted on the page's binder) and deleted when it leaves."""
    import shiboken6

    from review.core import inspector_service
    from ui.controls.build import adopt
    from widgets.range_page import RangePage

    # The same button again leaves the page.
    shown = ctx.widgets.get_or_none(RANGE_PAGE)
    if (shown is not None and shiboken6.isValid(shown) and inspector_service.is_showing(ctx, shown)
            and shown.property("openedFrom") == anchor.objectName() and bool(anchor.objectName())):
        inspector_service.pop(ctx)
        return
    page = RangePage(ctx.window, auto_tip="Back to each picture's own scale (the 1st to 99th percentile "
                                          "of its pixels).")
    page.hide()
    ctx.widgets.register(RANGE_PAGE, page)
    ctx.widgets.register("_nw_range_lo_edit", page.low_edit)
    ctx.widgets.register("_nw_range_hi_edit", page.high_edit)
    ctx.widgets.register("_nw_range_auto_btn", page.auto_button)
    page.setProperty("openedFrom", anchor.objectName())
    chosen = nwc.display_range(ctx)
    page.setCaption(f"{nwc.display_key(ctx.state.feature_slice('nanowell')).upper()} — the brightness window "
                    "every picture on this page is drawn in.")
    page.setRange(None if chosen is None else chosen[0], None if chosen is None else chosen[1])
    page.setExtent(*crops_extent(ctx.state.feature_slice("nanowell")))     # the slider spans the crops read so far (P3)
    adopt(DISPLAY_RANGE, page, ctx.widgets.get("_nw_binder"))
    inspector_service.push(ctx, "nanowell/display_range", RANGE_TITLE, page, tab="appearance", anchor=anchor,
                           owned=True)


def crops_extent(st) -> tuple[float | None, float | None]:
    """The least and greatest finite pixel of every crop read so far of the page's picture channel, or
    ``(None, None)`` before any: what the Display range page's slider spans (design tracker P3)."""
    import numpy as np

    channel = nwc.page_image_channel(st)
    lows, highs = [], []
    for by_timepoint in list(st.crops.values()):
        for crop in (by_timepoint or {}).values():
            image = getattr(crop, "image", None)
            if image is None or getattr(crop, "channel", "") != channel:
                continue
            values = np.asarray(image, dtype="float64")
            values = values[np.isfinite(values)]
            if values.size:
                lows.append(float(values.min()))
                highs.append(float(values.max()))
    return (min(lows), max(highs)) if lows else (None, None)
