"""How a picture of nanowells looks at the images, for a request: its channel, which plane of a Z stack, and the brightness.

What the request leaves out is as the page opens a dataset. The **Display range** a person saved on the page is used when the
request asks for it (``saved_window``), and named in the answer when it was not.
"""

from __future__ import annotations

from agent.protocol import Refused, need
from review.data.dataset_dims import measured_page
from review.domain.z_view import ZView

from . import full_montage_compute as fmc
from . import z_bar_compute as zbc
from .controller import channel_display_key
from .distribution_compute import match_channel

PHASE = "phase"
#: The views (``_agent_page.SECTIONS``) whose picture the page itself draws from images.
PICTURES = ("array", "extremes", "gallery")
NO_PLANES = "This dataset's images are single planes, so there is no plane or projection to choose. Leave both out."
SAVED_RANGE = "The Display range saved on the Nanowells page for this channel, the same for every picture, so pictures can be compared."
OWN_RANGE = ("The 1st to the 99th percentile of the images in this picture together. Another answer has another window: give "
             "window_low and window_high to compare with it.")
ASKED_RANGE = "The window asked for, the same for every picture, so pictures can be compared."


def image_channel(data, asked: str) -> str:
    """The channel as the page's functions take it: ``""`` for the phase image."""
    if asked.strip().lower() in {PHASE, (data.phase_token or PHASE).lower()}:
        return ""
    found = match_channel(asked, data.image_channels)
    if not found:
        need(asked, [PHASE, *data.image_channels], "image channel")
    return found


def plane_view(data, params, well: str = "", timepoint: str = "", channel: str = "") -> ZView:
    """The plane or projection *params* asks for, else what the page opens this dataset on."""
    if params.plane is None and params.projection is None:
        return zbc.opening_view(data)
    if params.plane is not None and params.projection is not None:
        raise Refused("Ask for one plane or for a projection of the planes, not both.")
    pages = 0
    if not (data.z_block or {}).get("handling") and well:       # a run from before Z was recorded: the file says
        source, _why = fmc.montage_source(data, well, timepoint, channel)
        pages = int(getattr(source, "depth", 0) or 0)
    held = zbc.plan(data, pages)
    if held.depth < 2:
        raise Refused(NO_PLANES)
    if params.projection is not None:
        return ZView(params.projection)
    numbers = tuple(held.numbers or range(1, held.depth + 1))
    need(params.plane, numbers, "plane")
    return ZView("plane", measured_page(params.plane - 1, held.depth, held.numbers))


def saved_range(ctx, data, channel: str) -> tuple[float, float] | None:
    """The person's own Display range for *channel* (``""``: phase)."""
    st = ctx.state.feature_slice("nanowell")
    probe = type(st)(data=data)
    return st.display_ranges.get(channel_display_key(probe, channel))


def window(ctx, data, params, channel: str) -> tuple[tuple[float, float] | None, str]:
    """``(the brightness window asked for, what it is)``; ``None`` for one taken from the picture."""
    low, high = params.window_low, params.window_high
    if params.saved_window:
        if low is not None or high is not None:
            raise Refused("Give window_low and window_high, or saved_window, not both.")
        if (saved := saved_range(ctx, data, channel)) is None:
            raise Refused(f"No Display range is saved on the Nanowells page for {channel or PHASE}. Give window_low and window_high.")
        return saved, SAVED_RANGE
    if (low is None) != (high is None):
        raise Refused("Give window_low and window_high together, or neither.")
    if low is None:
        return None, OWN_RANGE
    if not high > low:
        raise Refused(f"The brightness window must rise, and {low:g} to {high:g} does not.")
    return (float(low), float(high)), ASKED_RANGE


def saved_not_used(ctx, data, channel: str, used) -> list[str]:
    """The saved Display range in the page's words, where the picture has another."""
    saved = saved_range(ctx, data, channel)
    return [] if saved is None or tuple(saved) == tuple(used or ()) else [
        f"Display range{f' of {channel}' if channel else ''}: {saved[0]:g} to {saved[1]:g}"]


def put_on(page, ctx, params) -> None:
    """The channel, plane and brightness of *params* on a request's page, for a picture the page itself draws."""
    st = page.st
    st.image_channel = channel = image_channel(st.data, params.image_channel)
    st.z_view = plane_view(st.data, params, st.well, st.timepoint, channel)
    chosen, page.window_is = window(ctx, st.data, params, channel)
    if chosen is not None:
        st.display_ranges[channel_display_key(st, channel)] = tuple(chosen)
